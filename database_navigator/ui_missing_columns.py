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

"""Missing-column marker and its nonmodal overlay for the Free SQL editor."""

import tkinter as tk
from tkinter import font, ttk


class MissingColumnsPopover(tk.Frame):
    def __init__(self, parent, caption, title, editor):
        super().__init__(parent, background='#a56300', padx=1, pady=1)
        self.editor = editor
        self.message = ''
        self.title = title
        self.marker_font = font.nametofont('TkHeadingFont', root=parent)
        self.marker = tk.Label(caption, font=self.marker_font, takefocus=True,
                               background='#fff0c2', foreground='#583400', highlightcolor='#a56300',
                               highlightbackground='#fff0c2', highlightthickness=1, padx=4, pady=0,
                               borderwidth=1, relief='raised', cursor='hand2')
        caption.bind('<Configure>', self.update_marker)
        for sequence in ('<Button-1>', '<Return>', '<space>'):
            self.marker.bind(sequence, self.toggle)
        self.body = tk.Text(self, wrap='word', width=1, height=1, padx=8, pady=4,
                            background='#fff0c2', foreground='#583400', font='TkDefaultFont',
                            borderwidth=0, highlightthickness=0, state='disabled', takefocus=False,
                            exportselection=False)
        self.scroll = ttk.Scrollbar(self, orient='vertical', command=self.body.yview)
        self.body.configure(yscrollcommand=self.scroll.set)
        self.body.pack(side='left', fill='both', expand=True)
        self.body.bind('<Map>', self.fit_height)
        self.body.bind('<Configure>', self.fit_height)
        self.marker.bind('<Configure>', self.reposition)
        editor.bind('<Configure>', self.reposition, add=True)
        self.window = parent.winfo_toplevel()
        self.escape_binding = self.window.bind('<Escape>', self.dismiss, add=True)
        self.click_binding = self.window.bind('<ButtonPress-1>', self.outside_click, add=True)

    def destroy(self):
        self.window.unbind('<Escape>', self.escape_binding)
        self.window.unbind('<ButtonPress-1>', self.click_binding)
        super().destroy()

    def set_message(self, message):
        self.dismiss()
        self.message = message
        if message:
            self.update_marker()
            self.marker.pack(side='left', padx=(4, 0))
        else:
            self.marker.pack_forget()

    def update_marker(self, event=None):
        opened = bool(self.winfo_manager())
        action, arrow = ('Hide', '▴') if opened else ('Show', '▾')
        # The pack gap, horizontal padding, focus ring, and border take 16 pixels.
        available = self.marker.master.winfo_width() - self.title.winfo_reqwidth() - 16
        for text in (f'{action} missing columns {arrow}', f'{action} {arrow}', f'!{arrow}'):
            if self.marker_font.measure(text) <= available:
                break
        self.marker.configure(text=text, relief='sunken' if opened else 'raised')

    def show(self):
        if not self.message:
            return
        self.body.configure(state='normal')
        self.body.replace('1.0', 'end', self.message)
        self.body.configure(state='disabled')
        self.body.yview_moveto(0)
        self.place(in_=self.editor, y=2, bordermode='ignore')
        self.update_marker()
        self.reposition()
        self.lift()

    def reposition(self, event=None):
        if self.winfo_manager():
            available = max(1, self.editor.winfo_width() - 4)
            width = min(420, available)
            left = self.marker.winfo_rootx() - self.editor.winfo_rootx()
            self.place_configure(x=max(2, min(left, available - width + 2)), width=width)

    def fit_height(self, event):
        lines = self.body.count('1.0', 'end', 'displaylines', return_ints=True)
        height = max(1, min(lines, 6))
        if int(self.body.cget('height')) != height:
            self.body.configure(height=height)
        if lines > height:
            self.scroll.pack(side='right', fill='y')
        else:
            self.scroll.pack_forget()

    def toggle(self, event):
        if self.winfo_manager():
            self.dismiss()
        else:
            self.show()
        return 'break'

    def outside_click(self, event):
        if event.widget not in (self.marker, self, self.body, self.scroll):
            self.dismiss()

    def dismiss(self, event=None):
        if self.winfo_manager():
            self.place_forget()
            self.update_marker()
