# Copyright (C) 2026 vkocubinsky
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""Bounded background jobs with worker-local sessions and nonblocking shutdown."""

from collections import deque
from contextlib import ExitStack
from concurrent.futures import Future
from functools import wraps
from queue import Empty, Queue
from threading import Event, Lock, Thread


__all__ = ["DatabaseWorkers", "PendingTasks", "worker_steps"]


class _WorkflowResult(Future):
    """Advance a workflow when each submitted job finishes, without waiting on a worker."""

    def __init__(self, steps, finish_started):
        super().__init__()
        self._steps = steps
        self._finish_started = finish_started
        self._cancellable_step = None
        self._advance(None)

    def cancel(self):
        step = self._cancellable_step
        return step.cancel() if step is not None else self.cancelled()

    def running(self):
        step = self._cancellable_step
        return step is not None and not self.done() and (step.running() or step.done())

    def _advance(self, completed):
        try:
            if completed is None:
                step = next(self._steps)
            elif completed.cancelled():
                self._steps.close()
                super().cancel()
                # This composite future has no executor to notify wait()/as_completed().
                self.set_running_or_notify_cancel()
                return
            elif (error := completed.exception()) is not None:
                step = self._steps.throw(error)
            else:
                step = self._steps.send(completed.result())
        except StopIteration as done:
            self.set_result(done.value)
        except Exception as exc:
            self.set_exception(exc)
        else:
            if completed is None or not self._finish_started:
                self._cancellable_step = step
            step.add_done_callback(self._advance)
        finally:
            if self.done():
                self._cancellable_step = None


def worker_steps(method=None, *, finish_started=False):
    """A method yields worker futures and returns the value of the complete operation."""
    def decorate(method):
        @wraps(method)
        def submit(*args, **kwargs):
            return _WorkflowResult(method(*args, **kwargs), finish_started)
        return submit
    return decorate if method is None else decorate(method)


class DatabaseWorkers:
    def __init__(self, session_factory, max_workers=4, *, on_closed=None, name='database-reader'):
        if not isinstance(max_workers, int) or isinstance(max_workers, bool) or max_workers < 1:
            raise ValueError("Worker count must be a positive integer.")
        self.session_factory = session_factory
        self._workers_remaining = max_workers
        self._on_closed = on_closed
        self.jobs = Queue()
        self.stopping = Event()
        self._lock = Lock()
        self.threads = [Thread(target=self._run, name=f"{name}-{i + 1}", daemon=True)
                        for i in range(max_workers)]
        for thread in self.threads:
            thread.start()

    def submit(self, operation, *args):
        """Run a named session method or a callable taking (session, *args)."""
        future = Future()
        with self._lock:
            if self.stopping.is_set():
                self._cancel_unstarted(future)
            else:
                self.jobs.put((future, operation, args))
        return future

    @staticmethod
    def _cancel_unstarted(future):
        # A job removed from the queue has no executor left to notify waiters.
        future.cancel()
        future.set_running_or_notify_cancel()

    def close(self):
        cancelled = []
        with self._lock:
            if self.stopping.is_set():
                return
            self.stopping.set()
            while True:
                try:
                    future, _, _ = self.jobs.get_nowait()
                except Empty:
                    break
                cancelled.append(future)
            for _ in self.threads:
                self.jobs.put(None)
        # Future callbacks may call submit/close; never run them under our lock.
        for future in cancelled:
            self._cancel_unstarted(future)

    def _run(self):
        try:
            with ExitStack() as resources:
                self._process_jobs(resources)
        finally:
            with self._lock:
                self._workers_remaining -= 1
                last_worker = self._workers_remaining == 0
            if last_worker and self._on_closed is not None:
                self._on_closed()

    def _process_jobs(self, resources):
        session = None
        while True:
            job = self.jobs.get()
            if job is None:
                break
            future, operation, args = job
            with self._lock:
                stopping = self.stopping.is_set()
                running = not stopping and future.set_running_or_notify_cancel()
            if stopping:
                self._cancel_unstarted(future)
            if not running:
                continue
            try:
                if session is None:
                    session = resources.enter_context(self.session_factory())
                if isinstance(operation, str):
                    result = getattr(session, operation)(*args)
                else:
                    result = operation(session, *args)
                future.set_result(result)
            except Exception as exc:
                future.set_exception(exc)


class PendingTasks:
    """Poll futures and deliver callbacks on the owning thread, with ordered saves."""

    def __init__(self):
        self.closed = False
        self.pending = []
        self._ordered_jobs = deque()
        self._ordered_job = None

    @property
    def busy(self):
        return (bool(self._ordered_jobs) or self._ordered_job is not None
                or any(current() for _, _, _, current in self.pending))

    def submit(self, operation, args, completed, failed, current=lambda: True):
        return self.watch(operation(*args), completed, failed, current)

    def watch(self, future, completed, failed, current=lambda: True):
        self.pending.append((future, completed, failed, current))
        return future

    def cancel_reads(self, *, stale_only=False):
        """Cancel pending reads where possible. Ordered operations have their own lifetime."""
        for future, _, _, current in self.pending:
            if not stale_only or not current():
                future.cancel()

    def queue_ordered(self, operation, args, completed, failed, current=lambda: True, *, wait=True):
        # Saves outlive navigation. New defaults reads must follow earlier saves.
        self._ordered_jobs.append((operation, args, completed, failed, current, wait))

    @staticmethod
    def _deliver(future, completed, failed):
        try:
            result = future.result()
        except Exception as exc:
            failed(exc)
        else:
            completed(result)

    def _poll_ordered(self):
        if self._ordered_job is not None:
            future, completed, failed, current = self._ordered_job
            if not future.done():
                return
            self._ordered_job = None
            if current():
                self._deliver(future, completed, failed)
        while not self.closed and self._ordered_jobs and self._ordered_job is None:
            operation, args, completed, failed, current, wait = self._ordered_jobs.popleft()
            if current():
                job = (operation(*args), completed, failed, current)
                if wait:
                    self._ordered_job = job
                else:
                    self.pending.append(job)

    def poll(self):
        if self.closed:
            return
        self._poll_ordered()
        pending, self.pending = self.pending, []
        for future, completed, failed, current in pending:
            if self.closed or not current():
                future.cancel()
            elif not future.done():
                self.pending.append((future, completed, failed, current))
            else:
                self._deliver(future, completed, failed)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel_reads()
        self.pending.clear()
        self._ordered_jobs.clear()
        if self._ordered_job is not None:
            self._ordered_job[0].cancel()
            self._ordered_job = None
