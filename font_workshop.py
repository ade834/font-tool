# -*- coding: utf-8 -*-
"""
========================================================================
  Font Workshop - GUI for the font pipeline
========================================================================
Launch with launch_font_workshop.bat (or: python font_workshop.py).
No code editing required:
  1. Enter your studio name (stored once, remembered after that)
  2. Enter order name / font name / preview text
  3. Pick the client's lettering image
  4. Click Generate, then open the results straight from the buttons
========================================================================
"""
import os, sys, json, shutil, subprocess, threading, queue, datetime, re
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

BASE      = os.path.dirname(os.path.abspath(__file__))
PIPELINE  = os.path.join(BASE, 'font_pipeline.py')
ORDERS    = os.path.join(BASE, 'orders')
SETTINGS  = os.path.join(BASE, 'settings.json')
GUIDE_IMG = os.path.join(BASE, 'client_template_guide.png')

ILLEGAL = re.compile(r'[\\/:*?"<>|]')

def load_settings():
    if os.path.exists(SETTINGS):
        try:
            with open(SETTINGS, encoding='utf-8') as fp:
                return json.load(fp)
        except Exception:
            pass
    return {}

def save_settings(data):
    with open(SETTINGS, 'w', encoding='utf-8') as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)

class App:
    def __init__(self, root):
        self.root = root
        root.title('Font Workshop')
        root.geometry('820x680')
        root.minsize(720, 600)

        self.img_path = None
        self.last_out = None
        self.log_q = queue.Queue()
        self.running = False

        pad = {'padx': 12, 'pady': 6}
        main = ttk.Frame(root, padding=14)
        main.pack(fill='both', expand=True)

        # ── Studio settings ──
        box1 = ttk.LabelFrame(main, text=' Studio (entered once, then remembered) ', padding=10)
        box1.pack(fill='x', **pad)
        ttk.Label(box1, text='Studio name (shown on watermark and license):').grid(row=0, column=0, sticky='w')
        self.store_var = tk.StringVar(value=load_settings().get('store_name', ''))
        ttk.Entry(box1, textvariable=self.store_var, width=36).grid(row=0, column=1, sticky='we', padx=8)
        box1.columnconfigure(1, weight=1)

        # ── Order ──
        box2 = ttk.LabelFrame(main, text=' This order ', padding=10)
        box2.pack(fill='x', **pad)
        labels = ['Order name (client or shop; used as folder name):',
                  'Font name (as it appears in the font list):',
                  'Preview text (the large line at the bottom):']
        defaults = [datetime.date.today().strftime('%m%d') + '_client',
                    'My Font', 'Hello World']
        self.order_var, self.font_var, self.sample_var = (tk.StringVar(value=v) for v in defaults)
        for i, (lab, var) in enumerate(zip(labels, [self.order_var, self.font_var, self.sample_var])):
            ttk.Label(box2, text=lab).grid(row=i, column=0, sticky='w', pady=3)
            ttk.Entry(box2, textvariable=var, width=36).grid(row=i, column=1, sticky='we', padx=8, pady=3)
        box2.columnconfigure(1, weight=1)

        # ── Image ──
        box3 = ttk.LabelFrame(main, text=' Client lettering sheet (7 rows, black on white) ', padding=10)
        box3.pack(fill='x', **pad)
        ttk.Button(box3, text='Choose image...', command=self.pick_image).grid(row=0, column=0)
        self.img_label = ttk.Label(box3, text='No image selected', foreground='#888')
        self.img_label.grid(row=0, column=1, sticky='w', padx=10)
        ttk.Button(box3, text='View client template guide', command=self.open_guide).grid(row=0, column=2, sticky='e')
        box3.columnconfigure(1, weight=1)

        # ── Actions ──
        ops = ttk.Frame(main)
        ops.pack(fill='x', **pad)
        self.go_btn = ttk.Button(ops, text='Generate', command=self.start)
        self.go_btn.pack(side='left')
        self.btn_wm    = ttk.Button(ops, text='Watermarked preview', state='disabled',
                                    command=lambda: self.open_out('preview_watermark.png'))
        self.btn_clean = ttk.Button(ops, text='Clean preview', state='disabled',
                                    command=lambda: self.open_out('preview_clean.png'))
        self.btn_dir   = ttk.Button(ops, text='Output folder', state='disabled',
                                    command=lambda: self.open_out(''))
        for b in (self.btn_wm, self.btn_clean, self.btn_dir):
            b.pack(side='left', padx=6)
        ttk.Button(ops, text='All orders', command=self.open_orders_root).pack(side='right')

        # ── Log ──
        box4 = ttk.LabelFrame(main, text=' Log ', padding=6)
        box4.pack(fill='both', expand=True, **pad)
        self.log = ScrolledText(box4, height=12, state='disabled', font=('Consolas', 10))
        self.log.pack(fill='both', expand=True)

        self.root.after(100, self.drain_log)

    # ── Events ──
    def pick_image(self):
        p = filedialog.askopenfilename(title='Choose the client lettering sheet',
                filetypes=[('Images', '*.png *.jpg *.jpeg *.bmp *.webp'), ('All files', '*.*')])
        if p:
            self.img_path = p
            self.img_label.config(text=os.path.basename(p), foreground='#000')

    def open_guide(self):
        if os.path.exists(GUIDE_IMG):
            os.startfile(GUIDE_IMG)
        else:
            messagebox.showinfo('Not found',
                                'Guide image missing. Run make_template_image.py once to create it.')

    def open_orders_root(self):
        os.makedirs(ORDERS, exist_ok=True)
        os.startfile(ORDERS)

    def open_out(self, name):
        if self.last_out:
            p = os.path.join(self.last_out, name) if name else self.last_out
            if os.path.exists(p):
                os.startfile(p)

    def println(self, text):
        self.log_q.put(text)

    def drain_log(self):
        try:
            while True:
                line = self.log_q.get_nowait()
                self.log.config(state='normal')
                self.log.insert('end', line + '\n')
                self.log.see('end')
                self.log.config(state='disabled')
        except queue.Empty:
            pass
        self.root.after(100, self.drain_log)

    # ── Run ──
    def start(self):
        if self.running:
            return
        store  = self.store_var.get().strip()
        order  = self.order_var.get().strip()
        fname  = self.font_var.get().strip() or order
        sample = self.sample_var.get().strip() or 'Hello World'

        if not store:
            messagebox.showwarning('Missing', 'Enter a studio name (it goes on the watermark and license).')
            return
        if not order:
            messagebox.showwarning('Missing', 'Enter an order name.')
            return
        if ILLEGAL.search(order):
            messagebox.showwarning('Invalid', r'Order name cannot contain \ / : * ? " < > |')
            return
        if not self.img_path or not os.path.exists(self.img_path):
            messagebox.showwarning('Missing', 'Choose the client lettering image first.')
            return

        save_settings({'store_name': store})

        order_dir = os.path.join(ORDERS, order)
        os.makedirs(order_dir, exist_ok=True)
        shutil.copy(self.img_path, os.path.join(order_dir, 'source.png'))
        with open(os.path.join(order_dir, 'config.txt'), 'w', encoding='utf-8') as fp:
            fp.write(f'font_name={fname}\npreview_text={sample}\n')

        self.running = True
        self.go_btn.config(state='disabled', text='Working...')
        for b in (self.btn_wm, self.btn_clean, self.btn_dir):
            b.config(state='disabled')
        self.println(f'--- Generating order "{order}" ---')
        threading.Thread(target=self.worker, args=(order, order_dir), daemon=True).start()

    def worker(self, order, order_dir):
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        try:
            proc = subprocess.Popen(
                [sys.executable, PIPELINE, order],
                cwd=BASE, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace')
            for line in proc.stdout:
                self.println(line.rstrip())
            code = proc.wait()
        except Exception as e:
            self.println(f'[error] {e}')
            code = -1
        self.root.after(0, self.finish, code, order_dir)

    def finish(self, code, order_dir):
        self.running = False
        self.go_btn.config(state='normal', text='Generate')
        if code == 0:
            self.last_out = os.path.join(order_dir, 'out')
            for b in (self.btn_wm, self.btn_clean, self.btn_dir):
                b.config(state='normal')
            self.println('--- Done. Use the buttons above to open the results. ---')
        else:
            self.println('--- Failed. See the error above. ---')
            self.println('    Usual causes: sheet is not 7 rows / characters touching / no blank space between rows.')

if __name__ == '__main__':
    root = tk.Tk()
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)   # crisp text on high-DPI displays
    except Exception:
        pass
    App(root)
    root.mainloop()
