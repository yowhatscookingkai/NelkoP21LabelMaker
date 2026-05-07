import tkinter as tk
from tkinter import filedialog, scrolledtext, simpledialog, messagebox
import asyncio
import threading
import io
from bleak import BleakScanner, BleakClient
from PIL import Image, ImageEnhance, ImageOps, ImageTk, ImageDraw, ImageFont
import barcode
from barcode.writer import ImageWriter

# NELKO P21 Constants
WRITE_CHAR_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"
READ_CHAR_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"

class NelkoP21App:
    def __init__(self, root):
        self.root = root
        self.root.title("Nelko P21 - Image Mode Designer")
        self.root.geometry("1100x750")
        
        # Core State
        self.client = None
        self.loop = asyncio.new_event_loop()
        self.elements = [] 
        self.selected_id = None
        
        # Editor Visuals
        self.handle_ids = []
        self.selection_box_id = None
        self.resizing = False
        self.active_handle = None
        
        # Scaling Fix State
        self.drag_start_mouse = (0, 0)
        self.drag_start_box = (0, 0, 0, 0)
        self.last_mouse = (0, 0)
        
        # Printer Settings
        self.target_width = 284   
        self.target_height = 96 
        self.display_scale = 3 
        self.density = 8
        self.print_contrast = 1.2 

        self.setup_ui()
        
        # Start the background Bluetooth thread
        threading.Thread(target=self._run_async_loop, daemon=True).start()

    def _run_async_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def setup_ui(self):
        """Creates the main interface components."""
        # --- Top Toolbar ---
        toolbar = tk.Frame(self.root, bd=1, relief=tk.RAISED, bg="#f5f5f5")
        toolbar.pack(side=tk.TOP, fill=tk.X)
        
        tk.Button(toolbar, text="📝 Add Text", command=self.add_text_as_image).pack(side=tk.LEFT, padx=5, pady=8)
        tk.Button(toolbar, text="⏸ Add Barcode", command=self.add_barcode).pack(side=tk.LEFT, padx=5)
        tk.Button(toolbar, text="🖼 Add Image", command=self.add_image).pack(side=tk.LEFT, padx=5)
        
        # Tools
        tk.Frame(toolbar, width=2, bg="#ddd").pack(side=tk.LEFT, fill=tk.Y, padx=10, pady=5)
        tk.Button(toolbar, text="↔ Center H", command=self.center_horizontal).pack(side=tk.LEFT, padx=2)
        tk.Button(toolbar, text="↕ Center V", command=self.center_vertical).pack(side=tk.LEFT, padx=2)
        
        tk.Button(toolbar, text="🗑 Delete", fg="red", command=self.delete_selected).pack(side=tk.RIGHT, padx=10)

        # --- Dark Settings Bar ---
        settings_bar = tk.Frame(self.root, bg="#2c3e50")
        settings_bar.pack(side=tk.TOP, fill=tk.X)
        
        self.battery_label = tk.Label(settings_bar, text="🔋 Battery: --%", bg="#2c3e50", fg="white")
        self.battery_label.pack(side=tk.LEFT, padx=15, pady=8)
        
        # Darkness Control
        tk.Label(settings_bar, text="Darkness:", bg="#2c3e50", fg="#bdc3c7").pack(side=tk.LEFT, padx=(20, 2))
        self.density_slider = tk.Scale(
            settings_bar, from_=0, to=15, orient=tk.HORIZONTAL, length=120, 
            bg="#2c3e50", fg="white", highlightthickness=0, 
            command=self.on_density_change
        )
        self.density_slider.set(8)
        self.density_slider.pack(side=tk.LEFT, padx=5)

        # Contrast Control
        tk.Label(settings_bar, text="Contrast:", bg="#2c3e50", fg="#bdc3c7").pack(side=tk.LEFT, padx=(20, 2))
        self.contrast_slider = tk.Scale(
            settings_bar, from_=0.5, to=3.0, resolution=0.1, orient=tk.HORIZONTAL, length=120, 
            bg="#2c3e50", fg="white", highlightthickness=0, 
            command=self.on_contrast_change
        )
        self.contrast_slider.set(1.2)
        self.contrast_slider.pack(side=tk.LEFT, padx=5)
        
        self.conn_label = tk.Label(settings_bar, text="Disconnected", bg="#2c3e50", fg="#e74c3c", font=("Arial", 10, "bold"))
        self.conn_label.pack(side=tk.RIGHT, padx=15)

        # --- The Canvas (Label Area) ---
        canvas_bg = tk.Frame(self.root, bg="#ecf0f1")
        canvas_bg.pack(fill=tk.BOTH, expand=True)
        
        self.canvas = tk.Canvas(
            canvas_bg, 
            width=self.target_width * self.display_scale, 
            height=self.target_height * self.display_scale, 
            bg="white", 
            highlightthickness=1, 
            highlightbackground="#95a5a6"
        )
        self.canvas.pack(pady=50)
        
        # Mouse Bindings
        self.canvas.bind("<ButtonPress-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)

        # --- Bottom Buttons ---
        action_frame = tk.Frame(self.root)
        action_frame.pack(pady=20)
        
        tk.Button(action_frame, text="🔌 CONNECT P21", command=self.start_connect, width=22, height=2).pack(side=tk.LEFT, padx=10)
        tk.Button(action_frame, text="🖨️ PRINT LABEL", bg="#27ae60", fg="white", font=("Arial", 12, "bold"), command=self.print_design, width=22, height=2).pack(side=tk.LEFT, padx=10)

        # Create a variable to store the number
        self.qty_var = tk.IntVar(value=1)

        # Add the spinbox (1-99) to the action frame
        self.qty_spin = tk.Spinbox(
            action_frame, 
            from_=1, 
            to=99, 
            textvariable=self.qty_var, 
            width=5,
            font=("Arial", 12)
        )
        self.qty_spin.pack(side=tk.LEFT, padx=5)

        # Log Console
        self.log_area = scrolledtext.ScrolledText(self.root, height=8, font=("Consolas", 10), bg="#ffffff")
        self.log_area.pack(side=tk.BOTTOM, fill=tk.X)

    # --- UI Event Handlers ---

    def on_density_change(self, val):
        self.density = int(val)

    def on_contrast_change(self, val):
        self.print_contrast = float(val)

    def log(self, msg):
        """Thread-safe logging to the text area."""
        def append():
            self.log_area.insert(tk.END, f"> {msg}\n")
            self.log_area.see(tk.END)
        self.root.after(0, append)

    # --- Text to Image Logic ---

    def add_text_as_image(self):
        """Converts text string into a PIL image, ensuring descenders aren't clipped."""
        text = simpledialog.askstring("Text Input", "Enter your text:")
        if not text:
            return

        font_size = 120
        try:
            # Using a common Linux path for Liberation Sans; fallback to default if missing
            font = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", font_size)
        except:
            font = ImageFont.load_default()

        # Create a temporary draw object to measure text accurately
        temp_img = Image.new("L", (1, 1), 255)
        draw = ImageDraw.Draw(temp_img)
        
        # textbbox returns (left, top, right, bottom)
        # This accurately captures the "tail" below the baseline
        bbox = draw.textbbox((0, 0), text, font=font)
        
        # Calculate true width and height based on the bounding box
        # bbox[0] and bbox[1] can be negative (especially for script fonts)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]

        # Create the image with the exact dimensions needed
        # We add a tiny 4px margin just for anti-aliasing breathing room
        txt_pil = Image.new("L", (tw + 4, th + 4), 255)
        txt_draw = ImageDraw.Draw(txt_pil)
        
        # We must draw at the negative offset of the bbox to align (0,0) 
        # with the actual start of the ink/pixels
        txt_draw.text((-bbox[0] + 2, -bbox[1] + 2), text, font=font, fill=0)

        self._create_img_element(txt_pil, "text_image")

    def _create_img_element(self, pil_img, element_type):
        """Helper to wrap a PIL image into a canvas element."""
        # Default start size (height 60px)
        initial_h = 60
        aspect = pil_img.width / pil_img.height
        initial_w = int(initial_h * aspect)
        
        display_img = pil_img.resize((initial_w, initial_h), Image.Resampling.LANCZOS)
        tk_img = ImageTk.PhotoImage(display_img)
        
        c_id = self.canvas.create_image(
            50, 50, 
            image=tk_img, 
            anchor="nw", 
            tags="element"
        )
        
        self.elements.append({
            "id": c_id, 
            "type": element_type, 
            "img_ref": tk_img,   # Must keep reference to avoid garbage collection
            "pil_ref": pil_img
        })
        
        self.selected_id = c_id
        self.center_horizontal()
        self.center_vertical()
        self.update_selection_visuals()

    # --- Interaction Logic (Scaling Fix) ---

    def on_click(self, event):
        item = self.canvas.find_closest(event.x, event.y)
        tags = self.canvas.gettags(item)
        
        # 1. Handle Selection
        if "handle" in tags:
            self.resizing = True
            self.active_handle = next(t for t in tags if t in ["nw", "ne", "sw", "se"])
        elif item and "element" in tags:
            self.resizing = False
            self.selected_id = item[0]
        else:
            self.selected_id = None
        
        # 2. State Snapshot (Prevents Exponential Scaling)
        if self.selected_id:
            self.drag_start_box = self.canvas.bbox(self.selected_id)
            self.drag_start_mouse = (event.x, event.y)
            self.last_mouse = (event.x, event.y)
        
        self.update_selection_visuals()

    def on_drag(self, event):
        if not self.selected_id:
            return

        if self.resizing:
            # Linear scaling math relative to start point
            total_dx = event.x - self.drag_start_mouse[0]
            total_dy = event.y - self.drag_start_mouse[1]
            
            x1, y1, x2, y2 = self.drag_start_box

            # Modify box based on which handle is pulled
            if "n" in self.active_handle: y1 += total_dy
            if "s" in self.active_handle: y2 += total_dy
            if "w" in self.active_handle: x1 += total_dx
            if "e" in self.active_handle: x2 += total_dx

            new_w = max(15, x2 - x1)
            new_h = max(15, y2 - y1)

            # Apply resizing to the PIL reference
            el = next(e for e in self.elements if e["id"] == self.selected_id)
            resized_pil = el["pil_ref"].resize((int(new_w), int(new_h)), Image.Resampling.LANCZOS)
            
            # Update the Tkinter display image
            el["img_ref"] = ImageTk.PhotoImage(resized_pil)
            self.canvas.itemconfig(self.selected_id, image=el["img_ref"])
            self.canvas.coords(self.selected_id, x1, y1)
        else:
            # Simple movement
            dx = event.x - self.last_mouse[0]
            dy = event.y - self.last_mouse[1]
            self.canvas.move(self.selected_id, dx, dy)
            self.last_mouse = (event.x, event.y)

        self.update_selection_visuals()

    def on_release(self, event):
        self.resizing = False

    def update_selection_visuals(self):
        """Redraws the blue dashed box and red handles around selection."""
        # Cleanup
        for h in self.handle_ids: self.canvas.delete(h)
        if self.selection_box_id: self.canvas.delete(self.selection_box_id)
        self.handle_ids = []
        
        if not self.selected_id:
            return
        
        x1, y1, x2, y2 = self.canvas.bbox(self.selected_id)
        
        # Dashed Border
        self.selection_box_id = self.canvas.create_rectangle(
            x1-2, y1-2, x2+2, y2+2, outline="#3498db", dash=(4, 4), width=2
        )
        
        # Corner Handles
        for px, py, name in [(x1,y1,"nw"), (x2,y1,"ne"), (x1,y2,"sw"), (x2,y2,"se")]:
            h = self.canvas.create_oval(
                px-5, py-5, px+5, py+5, 
                fill="white", outline="#e74c3c", width=2, tags=("handle", name)
            )
            self.handle_ids.append(h)

    # --- Utility Alignment Tools ---
    
    def center_horizontal(self):
        if not self.selected_id: return
        x1, y1, x2, y2 = self.canvas.bbox(self.selected_id)
        w = x2 - x1
        canvas_w = self.target_width * self.display_scale
        new_x = (canvas_w - w) / 2
        self.canvas.coords(self.selected_id, new_x, y1)
        self.update_selection_visuals()

    def center_vertical(self):
        if not self.selected_id: return
        x1, y1, x2, y2 = self.canvas.bbox(self.selected_id)
        h = y2 - y1
        canvas_h = self.target_height * self.display_scale
        new_y = (canvas_h - h) / 2
        self.canvas.coords(self.selected_id, x1, new_y)
        self.update_selection_visuals()

    def delete_selected(self):
        if self.selected_id:
            self.canvas.delete(self.selected_id)
            self.elements = [e for e in self.elements if e["id"] != self.selected_id]
            self.selected_id = None
            self.update_selection_visuals()

    # --- Barcode and Image Adders ---

    def add_barcode(self):
        data = simpledialog.askstring("Barcode", "Enter data:")
        if data:
            try:
                writer = ImageWriter()
                writer.set_options({"write_text": False})
                code = barcode.get('code128', data, writer=writer)
                buf = io.BytesIO()
                code.write(buf)
                buf.seek(0)
                self._create_img_element(Image.open(buf).convert("L"), "barcode")
            except Exception as e:
                messagebox.showerror("Error", f"Could not create barcode: {e}")

    def add_image(self):
        path = filedialog.askopenfilename()
        if path:
            self._create_img_element(Image.open(path).convert("L"), "user_image")

    # --- Printing Logic ---

    def print_design(self):
        """Renders the entire canvas into a single bitmap for the printer."""
        # Create blank label buffer
        full_buffer = Image.new("L", (self.target_width, self.target_height), 255)
        
        for el in self.elements:
            bbox = self.canvas.bbox(el["id"])
            if not bbox: continue
            
            # Map canvas coordinates back to printer coordinates (divide by scale)
            px = int(bbox[0] / self.display_scale)
            py = int(bbox[1] / self.display_scale)
            pw = int((bbox[2] - bbox[0]) / self.display_scale)
            ph = int((bbox[3] - bbox[1]) / self.display_scale)
            
            # Resize the high-res PIL source to the printer's needed dimensions
            pasted_img = el["pil_ref"].resize((max(1, pw), max(1, ph)), Image.Resampling.LANCZOS)
            full_buffer.paste(pasted_img, (px, py))

        # Printer requires 90 deg rotation for P21 label orientation
        full_buffer = full_buffer.rotate(90, expand=True)
        
        # Apply Post-Processing for Dithering
        full_buffer = ImageEnhance.Brightness(full_buffer).enhance(1.1) 
        full_buffer = ImageEnhance.Contrast(full_buffer).enhance(self.print_contrast)
        
        # Final 1-bit Floyd-Steinberg Dither
        full_buffer = full_buffer.convert('1', dither=Image.FLOYDSTEINBERG)
        
        # Prepare TSPL bitdata (284 * 12 bytes per line)
        bitdata = full_buffer.tobytes().ljust(3408, b"\xff")[:3408]

        # Get quantity from the UI variable
        qty = self.qty_var.get()

        # Pass it into the BLE sending function
        asyncio.run_coroutine_threadsafe(self.send_ble_job(bitdata, qty), self.loop)

    async def send_ble_job(self, bitdata, qty):
        if not self.client or not self.client.is_connected:
            self.log("Not connected to printer!")
            return
            
        header = (
            f"\x1b!o\r\n"
            f"DENSITY {self.density}\r\n"
            "SIZE 14.0 mm,40.0 mm\r\n"
            "GAP 0,0\r\n"
            "DIRECTION 1,1\r\n"
            "CLS\r\n"
            "BITMAP 0,0,12,284,1,"
        ).encode('ascii')
        

        footer = f"\r\nPRINT {qty}\r\n".encode('ascii')
        
        # Combine the header, image data, and the new print count
        payload = header + bitdata + footer
        
        self.log(f"Sending job ({len(payload)} bytes)...")
        
        # Send chunks over BLE
        for i in range(0, len(payload), 200):
            await self.client.write_gatt_char(WRITE_CHAR_UUID, payload[i:i+200])
        self.log("Print command sent!")

    # --- Bluetooth Connection Task ---

    def start_connect(self):
        asyncio.run_coroutine_threadsafe(self.connect_task(), self.loop)

    async def connect_task(self):
        try:
            self.log("Searching for Nelko P21...")
            devices = await BleakScanner.discover()
            target = next((d for d in devices if d.name and "P21" in d.name.upper()), None)
            
            if not target:
                self.log("Printer not found.")
                return

            self.client = BleakClient(target.address)
            await self.client.connect()
            
            self.root.after(0, lambda: self.conn_label.config(text=f"Online: {target.name}", fg="#2ecc71"))
            self.log(f"Connected to {target.name}")
            
            # Start status polling
            asyncio.create_task(self.poll_status())
            
        except Exception as e:
            self.log(f"Connection Failed: {e}")

    async def poll_status(self):
        """Periodically requests battery status."""
        while self.client and self.client.is_connected:
            try:
                await self.client.write_gatt_char(WRITE_CHAR_UUID, b"BATTERY?\r\n")
                await asyncio.sleep(0.5)
                
                # Check for a response on the readable char
                char = self.client.services.get_characteristic(READ_CHAR_UUID)
                if char and "read" in char.properties:
                    data = await self.client.read_gatt_char(READ_CHAR_UUID)
                    if data and b"BATTERY" in data:
                        self.root.after(0, lambda: self.battery_label.config(text=f"🔋 Battery: {data[8]}%"))
            except:
                pass 
            await asyncio.sleep(45)

if __name__ == "__main__":
    root = tk.Tk()
    app = NelkoP21App(root)
    root.mainloop()
