import tkinter as tk
from tkinter import Canvas, Button, Scale, filedialog, Label, Frame, ttk, messagebox, Toplevel, Text
import pandas as pd
import numpy as np
import os
import requests
from datetime import datetime
import time
from scipy.signal import butter, sosfiltfilt, find_peaks

# --- LIBRERÍAS DE CONEXIÓN ASÍNCRONA Y BLE ---
import asyncio
import threading
import queue

try:
    import bleak

    BLE_AVAILABLE = True
except ImportError:
    BLE_AVAILABLE = False

# --- LIBRERÍAS DE GOOGLE CLOUD ---
try:
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request

    GOOGLE_AUTH_AVAILABLE = True
except ImportError:
    GOOGLE_AUTH_AVAILABLE = False

# --- CONFIGURACIÓN DE GOOGLE HEALTHCARE API ---
PROJECT_ID = 'fihr-test-496320'
LOCATION = 'us-west1'
DATASET_ID = 'ecgdataset'
FHIR_STORE_ID = 'firhtest'
ARCHIVO_LLAVE = 'llave_secreta.json'
SCOPES = ['https://www.googleapis.com/auth/cloud-platform']

# --- CONFIGURACIÓN DE CONSTANTES BLE ESP32 ---
SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
CHARACTERISTIC_UUID_RX = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
CHARACTERISTIC_UUID_TX = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"


class DataVisualizer:
    def __init__(self):
        self.initialize_variables()
        self.setup_ui()
        self.setup_controls()

    def initialize_variables(self):
        self.data_matrix = None
        self.raw_data_matrix = None
        self.num_channels = 16
        self.animation_running = False
        self.current_row = 0
        self.colors = self._generate_colors()
        self.current_filename = ""
        self.after_id = None
        self._is_updating_slider = False
        self.last_hr_calc_time = 0.0
        self.hr_calc_interval = 0.5

        # --- Variables de control BLE ---
        self.ble_queue = queue.Queue()
        self.ble_client = None
        self.ble_loop = None
        self.ble_thread = None
        self.is_ble_mode = False
        self.is_streaming_ble = False

        # Elementos gráficos
        self.temporal_line_ids = []
        self.analysis_window_id = None
        self.polar_polygon_id = None
        self.hr_text_id = None

        self.polar_trail_ids = []
        self.polar_polygon_lines = []
        self.max_trail_length = 200
        self.red_yellow_palette = [f'#ff{g:02x}00' for g in range(256)]

        # Control Global de Línea Basal y Ventana Roja
        self.show_baseline_var = None
        self.show_red_window_var = None

        # Variables Zoom Normalizado (Auto)
        self.zoom_win = None
        self.zoom_canvases = []
        self.zoom_line_ids = []
        self.zoom_rect_ids = []
        self.zoom_scale_texts = []
        self.zoom_scale_bars = []
        self.zoom_zerolines = []

        # Variables Zoom Absoluto (Fijo 0.5mV)
        self.raw_zoom_win = None
        self.raw_zoom_canvases = []
        self.raw_zoom_line_ids = []
        self.raw_zoom_rect_ids = []
        self.raw_zoom_zerolines = []
        self.raw_zoom_offset_scale = None

        # Variables para Lupa de Canal Único (SuperZoom)
        self.single_ch_win = None
        self.single_ch_canvas = None
        self.single_ch_line_id = None
        self.single_ch_idx = -1
        self.single_ch_zeroline_id = None
        self.single_ch_scale_v = None
        self.single_ch_scale_h = None
        self.single_ch_scale_tick = None
        self.single_ch_scale_text_v = None
        self.single_ch_scale_text_h = None

    def _generate_colors(self):
        return [
            '#FF0000', '#FF4500', '#FF8C00', '#FFA500',
            '#FFD700', '#FFFF00', '#ADFF2F', '#7FFF00',
            '#00FF00', '#00FF7F', '#00FFFF', '#1E90FF',
            '#0000FF', '#8A2BE2', '#DA70D6', '#FF1493'
        ]

    def setup_ui(self):
        self.root = tk.Tk()
        self.root.title("Visualizador Multicanal PRO - 16 Canales")
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        max_width = min(1300, int(screen_width * 0.95))
        max_height = min(900, int(screen_height * 0.9))
        self.root.geometry(f"{max_width}x{max_height}")

        main_frame = Frame(self.root)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        warning_label = Label(main_frame,
                              text="⚠️ VERSIÓN PRO: Bidireccional FHIR Cloud, Adquisición BLE en Tiempo Real & Filtros DSP",
                              fg="#e74c3c", font=("Arial", 11, "bold"))
        warning_label.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))

        graphs_frame = Frame(main_frame)
        graphs_frame.pack(fill=tk.BOTH, expand=True)

        polar_size = 400
        self.center_x = polar_size // 2
        self.center_y = polar_size // 2
        self.canvas_polar = Canvas(graphs_frame, width=polar_size, height=polar_size, bg='white', relief='ridge', bd=2)
        self.canvas_polar.pack(side=tk.LEFT, padx=5)

        self.temporal_height = 400
        self.temporal_width = max_width - polar_size - 50
        self.canvas_temporal = Canvas(graphs_frame, width=self.temporal_width, height=self.temporal_height,
                                      bg='#121212', relief='ridge', bd=2)
        self.canvas_temporal.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=5)

        self.timeline_scale = Scale(main_frame, from_=0, to=100, orient=tk.HORIZONTAL,
                                    label="Línea de tiempo (Arrastra para desplazar manual / Congelado en BLE)",
                                    command=self._scrub_timeline,
                                    bg='#2c3e50', fg='white', troughcolor='#34495e', highlightthickness=0)
        self.timeline_scale.pack(fill=tk.X, side=tk.BOTTOM, pady=5)

    def setup_controls(self):
        control_wrapper = Frame(self.root)
        control_wrapper.pack(fill=tk.X, padx=10, pady=5)

        notebook = ttk.Notebook(control_wrapper)
        notebook.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # --- PESTAÑA 1: REPRODUCCIÓN ---
        tab1 = Frame(notebook)
        notebook.add(tab1, text="Reproducción")
        Label(tab1, text="Velocidad (ms):").grid(row=0, column=0)
        self.refresh_scale = Scale(tab1, from_=1, to=100, orient=tk.HORIZONTAL)
        self.refresh_scale.set(15)
        self.refresh_scale.grid(row=0, column=1)

        Label(tab1, text="Muestras ventana:").grid(row=0, column=2)
        self.sample_width_scale = Scale(tab1, from_=5, to=self.max_trail_length, orient=tk.HORIZONTAL)
        self.sample_width_scale.set(40)
        self.sample_width_scale.grid(row=0, column=3)

        Label(tab1, text="Salto (paso):").grid(row=0, column=4)
        self.jump_scale = Scale(tab1, from_=1, to=50, orient=tk.HORIZONTAL)
        self.jump_scale.set(2)
        self.jump_scale.grid(row=0, column=5)

        # Controles visuales (Línea basal y Recuadro rojo)
        self.show_baseline_var = tk.BooleanVar(value=False)
        cb_base = ttk.Checkbutton(tab1, text="Mostrar Línea Basal (0V)",
                                  variable=self.show_baseline_var, command=self._force_update_zooms)
        cb_base.grid(row=1, column=0, columnspan=3, pady=5, sticky=tk.W)

        self.show_red_window_var = tk.BooleanVar(value=True)
        cb_red_win = ttk.Checkbutton(tab1, text="Mostrar ventana de tiempo (Líneas rojas)",
                                     variable=self.show_red_window_var, command=self._force_update_zooms)
        cb_red_win.grid(row=1, column=3, columnspan=3, pady=5, sticky=tk.W)

        # --- PESTAÑA 2: ESCALADO TEMPORAL ---
        tab2 = Frame(notebook)
        notebook.add(tab2, text="Escalado Temporal")
        Label(tab2, text="Zoom Vertical:").grid(row=0, column=0)
        self.vertical_zoom_scale = Scale(tab2, from_=0.1, to=5.0, resolution=0.1, orient=tk.HORIZONTAL)
        self.vertical_zoom_scale.set(1.0)
        self.vertical_zoom_scale.grid(row=0, column=1)

        Label(tab2, text="Ventana Tiempo:").grid(row=0, column=2)
        self.temporal_window_scale = Scale(tab2, from_=100, to=3000, resolution=100, orient=tk.HORIZONTAL)
        self.temporal_window_scale.set(1000)
        self.temporal_window_scale.grid(row=0, column=3)

        # --- PESTAÑA 3: CORRECCIÓN ---
        tab3 = Frame(notebook)
        notebook.add(tab3, text="Corrección")

        # Frecuencia global compartida (Fs)
        Label(tab3, text="Fs Global (Hz):", font=('Arial', 9, 'bold')).pack(side=tk.LEFT, padx=(10, 0), pady=5)
        self.fs_var = tk.StringVar(value="500")
        ttk.Entry(tab3, textvariable=self.fs_var, width=5).pack(side=tk.LEFT, padx=5, pady=5)
        ttk.Separator(tab3, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        # Filtro Notch (Bandstop)
        frame_notch = Frame(tab3)
        frame_notch.pack(side=tk.LEFT, padx=5, pady=5)
        Label(frame_notch, text="Filtro Notch (60Hz)", font=('Arial', 9, 'bold')).grid(row=0, column=0, columnspan=3,
                                                                                       pady=2)
        Label(frame_notch, text="Ancho:").grid(row=1, column=0, sticky=tk.E)
        self.bw_var = tk.StringVar(value="2.0")
        ttk.Entry(frame_notch, textvariable=self.bw_var, width=4).grid(row=1, column=1, padx=2)
        Label(frame_notch, text="Orden:").grid(row=2, column=0, sticky=tk.E)
        self.order_var = tk.StringVar(value="4")
        ttk.Entry(frame_notch, textvariable=self.order_var, width=4).grid(row=2, column=1, padx=2)
        Button(frame_notch, text="APLICAR", bg="#e67e22", fg="white", font=('Arial', 8, 'bold'),
               command=self.apply_notch_filter).grid(row=1, column=2, rowspan=2, padx=5)

        ttk.Separator(tab3, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        # Filtro Pasa-Altas (Corrector Basal)
        frame_hp = Frame(tab3)
        frame_hp.pack(side=tk.LEFT, padx=5, pady=5)
        Label(frame_hp, text="Corrección Basal (HP)", font=('Arial', 9, 'bold')).grid(row=0, column=0, columnspan=3,
                                                                                      pady=2)
        Label(frame_hp, text="Fc (Hz):").grid(row=1, column=0, sticky=tk.E)
        self.hp_fc_var = tk.StringVar(value="0.5")
        ttk.Entry(frame_hp, textvariable=self.hp_fc_var, width=4).grid(row=1, column=1, padx=2)
        Label(frame_hp, text="Orden:").grid(row=2, column=0, sticky=tk.E)
        self.hp_order_var = tk.StringVar(value="2")
        ttk.Entry(frame_hp, textvariable=self.hp_order_var, width=4).grid(row=2, column=1, padx=2)
        Button(frame_hp, text="APLICAR", bg="#2980b9", fg="white", font=('Arial', 8, 'bold'),
               command=self.apply_highpass_filter).grid(row=1, column=2, rowspan=2, padx=5)

        ttk.Separator(tab3, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        # Filtro Promediador (MA)
        frame_ma = Frame(tab3)
        frame_ma.pack(side=tk.LEFT, padx=5, pady=5)
        Label(frame_ma, text="Suavizado (MA)", font=('Arial', 9, 'bold')).grid(row=0, column=0, columnspan=2, pady=2)
        Label(frame_ma, text="Ventana (n):").grid(row=1, column=0, sticky=tk.E)
        self.ma_window_var = tk.StringVar(value="10")
        ttk.Entry(frame_ma, textvariable=self.ma_window_var, width=5).grid(row=1, column=1, padx=2)
        Button(frame_ma, text="SUAVIZAR", bg="#1abc9c", fg="white", font=('Arial', 8, 'bold'),
               command=self.apply_moving_average_filter).grid(row=2, column=0, columnspan=2, pady=2)

        ttk.Separator(tab3, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        # Interpolación
        frame_interp = Frame(tab3)
        frame_interp.pack(side=tk.LEFT, padx=5, pady=5)
        Label(frame_interp, text="Interpolar", font=('Arial', 9, 'bold')).grid(row=0, column=0, columnspan=2, pady=2)
        Label(frame_interp, text="CH (1-16):").grid(row=1, column=0, sticky=tk.E)
        self.channel_to_correct_var = tk.StringVar(value="1")
        ttk.Spinbox(frame_interp, from_=1, to=16, textvariable=self.channel_to_correct_var, width=4).grid(row=1,
                                                                                                          column=1,
                                                                                                          padx=2)
        Button(frame_interp, text="CORREGIR", bg="#9b59b6", fg="white", font=('Arial', 8, 'bold'),
               command=self.interpolate_channel).grid(row=2, column=0, columnspan=2, pady=2)

        ttk.Separator(tab3, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        # Rotación
        frame_rotate = Frame(tab3)
        frame_rotate.pack(side=tk.LEFT, padx=5, pady=5)
        Label(frame_rotate, text="Rotación Espacial", font=('Arial', 9, 'bold')).grid(row=0, column=0, pady=2)
        Button(frame_rotate, text="ROTAR 90° ↺", bg="#34495e", fg="white", font=('Arial', 8, 'bold'),
               command=self.rotate_90_left).grid(row=1, column=0, rowspan=2, pady=2)

        # --- PESTAÑA 4: BIOMETRÍA ---
        tab4 = Frame(notebook)
        notebook.add(tab4, text="Biometría (HR)")

        frame_hr = Frame(tab4)
        frame_hr.pack(side=tk.LEFT, padx=15, pady=5)
        Label(frame_hr, text="Frecuencia Cardíaca (BPM) Automática", font=('Arial', 9, 'bold')).grid(row=0, column=0,
                                                                                                     columnspan=2,
                                                                                                     pady=2)

        Label(frame_hr, text="Canal ECG Referencia (1-16):").grid(row=1, column=0, sticky=tk.E)
        self.hr_channel_var = tk.StringVar(value="1")
        ttk.Spinbox(frame_hr, from_=1, to=16, textvariable=self.hr_channel_var, width=5).grid(row=1, column=1, padx=5,
                                                                                              sticky=tk.W)

        self.enable_hr_var = tk.BooleanVar(value=True)
        cb_hr = ttk.Checkbutton(frame_hr, text="Habilitar Detección en Vivo", variable=self.enable_hr_var)
        cb_hr.grid(row=2, column=0, columnspan=2, pady=2)

        # --- PESTAÑA 5: EXPEDIENTE FHIR (SA) ---
        tab5 = Frame(notebook)
        notebook.add(tab5, text="Expediente FHIR")

        f_demo = Frame(tab5)
        f_demo.pack(side=tk.LEFT, padx=10, pady=5, fill=tk.Y)

        Label(f_demo, text="ID Paciente:").grid(row=0, column=0, sticky=tk.E)
        self.p_id_ent = ttk.Entry(f_demo, width=15)
        self.p_id_ent.insert(0, "paciente-001")
        self.p_id_ent.grid(row=0, column=1, pady=2)

        Label(f_demo, text="Nombre:").grid(row=1, column=0, sticky=tk.E)
        self.p_name_ent = ttk.Entry(f_demo, width=15)
        self.p_name_ent.grid(row=1, column=1, pady=2)

        Label(f_demo, text="Edad:").grid(row=2, column=0, sticky=tk.E)
        self.p_age_ent = ttk.Spinbox(f_demo, from_=0, to=120, width=5)
        self.p_age_ent.set(30)
        self.p_age_ent.grid(row=2, column=1, pady=2, sticky=tk.W)

        Label(f_demo, text="Género:").grid(row=3, column=0, sticky=tk.E)
        self.p_gender_cb = ttk.Combobox(f_demo, values=["male", "female", "other", "unknown"], width=10)
        self.p_gender_cb.set("male")
        self.p_gender_cb.grid(row=3, column=1, pady=2)

        ttk.Separator(tab5, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        f_notes = Frame(tab5)
        f_notes.pack(side=tk.LEFT, padx=10, pady=5, fill=tk.BOTH, expand=True)
        Label(f_notes, text="Observaciones / Notas Clínicas:").pack(anchor="w")
        self.p_notes_txt = Text(f_notes, width=35, height=4, font=("Arial", 9))
        self.p_notes_txt.pack(fill=tk.BOTH, expand=True)

        ttk.Separator(tab5, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=5, pady=5)

        f_cloud_btns = Frame(tab5)
        f_cloud_btns.pack(side=tk.LEFT, padx=15)

        self.upload_btn = Button(f_cloud_btns, text="⬆ SUBIR A CLOUD", bg="#e67e22", fg="white",
                                 font=("Arial", 9, "bold"), command=self.upload_to_fhir, width=18, height=1)
        self.upload_btn.pack(pady=5)

        self.download_btn = Button(f_cloud_btns, text="⬇ DESCARGAR", bg="#8e44ad", fg="white",
                                   font=("Arial", 9, "bold"), command=self.download_from_fhir, width=18, height=1)
        self.download_btn.pack(pady=5)

        # --- PESTAÑA 6: CONEXIÓN BLE ESP32 ---
        tab6 = Frame(notebook)
        notebook.add(tab6, text="Conexión BLE")

        f_ble_ctrl = Frame(tab6)
        f_ble_ctrl.pack(side=tk.LEFT, padx=10, pady=5)

        self.ble_connect_btn = Button(f_ble_ctrl, text="🔗 CONECTAR ESP32", bg="#2980b9", fg="white",
                                      font=("Arial", 9, "bold"),
                                      command=self.connect_ble, width=18)
        self.ble_connect_btn.grid(row=0, column=0, padx=5, pady=2)

        self.ble_disconnect_btn = Button(f_ble_ctrl, text="❌ DESCONECTAR", bg="#7f8c8d", fg="white",
                                         font=("Arial", 9, "bold"),
                                         command=self.disconnect_ble, width=18, state="disabled")
        self.ble_disconnect_btn.grid(row=0, column=1, padx=5, pady=2)

        self.ble_stream_start_btn = Button(f_ble_ctrl, text="▶ INICIAR STREAM", bg="#27ae60", fg="white",
                                           font=("Arial", 9, "bold"),
                                           command=self.start_ble_stream, width=18, state="disabled")
        self.ble_stream_start_btn.grid(row=1, column=0, padx=5, pady=2)

        self.ble_stream_stop_btn = Button(f_ble_ctrl, text="⏸ DETENER STREAM", bg="#c0392b", fg="white",
                                          font=("Arial", 9, "bold"),
                                          command=self.stop_ble_stream, width=18, state="disabled")
        self.ble_stream_stop_btn.grid(row=1, column=1, padx=5, pady=2)

        self.ble_status_lbl = Label(tab6, text="Estado BLE: Desconectado", fg="#7f8c8d", font=("Arial", 10, "bold"))
        self.ble_status_lbl.pack(side=tk.LEFT, padx=20)

        # --- BOTONES PRINCIPALES LATERALES ---
        btn_frame = Frame(control_wrapper)
        btn_frame.pack(side=tk.RIGHT, padx=10)

        Button(btn_frame, text="CARGAR LOCAL", bg="#3498db", fg="white", command=self.load_data, width=15).pack(pady=2)

        self.play_pause_btn = Button(btn_frame, text="INICIAR ▶", bg="#2ecc71", fg="white", font=("Arial", 9, "bold"),
                                     command=self.toggle_animation, width=15)
        self.play_pause_btn.pack(pady=2)

        zoom_buttons_frame = Frame(btn_frame)
        zoom_buttons_frame.pack(pady=2)
        Button(zoom_buttons_frame, text="ZOOM AUTO", bg="#9b59b6", fg="white", command=self.open_zoom_window,
               width=15).pack(side=tk.LEFT, padx=2)
        Button(zoom_buttons_frame, text="ZOOM 0.5mV", bg="#8e44ad", fg="white", command=self.open_raw_zoom_window,
               width=15).pack(side=tk.LEFT, padx=2)

        Button(btn_frame, text="EXPORTAR DATOS", bg="#f39c12", fg="white", command=self.export_csv, width=32).pack(
            pady=2)

    # =========================================================================
    # LÓGICA Y PROCESAMIENTO ASÍNCRONO BLUETOOTH LOW ENERGY (BLE)
    # =========================================================================
    def start_ble_thread(self):
        if not BLE_AVAILABLE:
            messagebox.showerror("Error", "La librería bleak no está instalada. Ejecuta 'pip install bleak'.")
            return
        self.ble_loop = asyncio.new_event_loop()
        self.ble_thread = threading.Thread(target=self._run_ble_loop, args=(self.ble_loop,), daemon=True)
        self.ble_thread.start()

    def _run_ble_loop(self, loop):
        asyncio.set_event_loop(loop)
        loop.run_forever()

    def update_ble_ui_status(self, status_text, color="#7f8c8d"):
        try:
            self.root.after(0, lambda: self.ble_status_lbl.config(text=f"Estado BLE: {status_text}", fg=color))
        except Exception:
            pass

    def connect_ble(self):
        if self.ble_thread is None:
            self.start_ble_thread()
        asyncio.run_coroutine_threadsafe(self._connect_ble_async(), self.ble_loop)

    async def _connect_ble_async(self):
        self.update_ble_ui_status("Buscando 'RHD_Streamer_Final'...", "#d35400")
        try:
            device = await bleak.BleakScanner.find_device_by_filter(
                lambda d, m: d.name == "RHD_Streamer_Final", timeout=5.0
            )
            if not device:
                self.update_ble_ui_status("No encontrado", "#c0392b")
                return

            self.ble_client = bleak.BleakClient(device)
            await self.ble_client.connect()

            self.update_ble_ui_status("Conectado", "#27ae60")
            self.root.after(0, self._setup_ui_for_ble_connected)

            while not self.ble_queue.empty():
                self.ble_queue.get()

            self.root.after(0, self._init_rolling_matrix_for_ble)

            await self.ble_client.start_notify(CHARACTERISTIC_UUID_TX, self._ble_notification_handler)

        except Exception as e:
            self.update_ble_ui_status(f"Error: {str(e)}", "#c0392b")

    def _setup_ui_for_ble_connected(self):
        self.ble_connect_btn.config(state="disabled")
        self.ble_disconnect_btn.config(state="normal", bg="#c0392b")
        self.ble_stream_start_btn.config(state="normal")

    def _ble_notification_handler(self, sender, data):
        if len(data) == 224:
            raw_samples = np.frombuffer(data, dtype=np.uint16)
            matrix_chunk = raw_samples.reshape(7, 16).T
            scaled_chunk = (matrix_chunk.astype(np.float64) - 32768) * 0.195e-6
            self.ble_queue.put(scaled_chunk)

    def _init_rolling_matrix_for_ble(self):
        self.stop_animation()
        self.raw_data_matrix = np.zeros((16, 2000))
        self.data_matrix = self.raw_data_matrix.copy()
        self.num_channels = 16
        self._normalize_data()

        self._draw_temporal_grid()
        self._draw_polar_grid()
        self._initialize_dynamic_elements()

        self.is_ble_mode = True
        self.timeline_scale.config(to=1999)
        self._is_updating_slider = True
        self.timeline_scale.set(1999)
        self._is_updating_slider = False
        self.current_row = 1999

        self.current_filename = "Streaming_BLE_ESP32"
        self.root.title(f"Visualizador Multicanal PRO - 16 Canales LIVE [BLE active]")

    def start_ble_stream(self):
        if self.ble_client and self.ble_client.is_connected:
            asyncio.run_coroutine_threadsafe(self._send_ble_cmd('1'), self.ble_loop)
            self.is_streaming_ble = True
            self.ble_stream_start_btn.config(state="disabled")
            self.ble_stream_stop_btn.config(state="normal")
            self.update_ble_ui_status("Streaming Activo", "#27ae60")
            self.start_animation()

    def stop_ble_stream(self):
        if self.ble_client and self.ble_client.is_connected:
            asyncio.run_coroutine_threadsafe(self._send_ble_cmd('0'), self.ble_loop)
            self.is_streaming_ble = False
            self.ble_stream_start_btn.config(state="normal")
            self.ble_stream_stop_btn.config(state="disabled")
            self.update_ble_ui_status("Stream Detenido", "#d35400")

    def disconnect_ble(self):
        if self.ble_loop:
            asyncio.run_coroutine_threadsafe(self._disconnect_ble_async(), self.ble_loop)

    async def _disconnect_ble_async(self):
        try:
            if self.ble_client:
                await self.ble_client.write_gatt_char(CHARACTERISTIC_UUID_RX, b'0')
                await self.ble_client.stop_notify(CHARACTERISTIC_UUID_TX)
                await self.ble_client.disconnect()
        except Exception:
            pass
        self.is_streaming_ble = False
        self.is_ble_mode = False
        self.update_ble_ui_status("Desconectado", "#7f8c8d")
        try:
            self.root.after(0, self._reset_ui_post_ble)
        except Exception:
            pass

    def _reset_ui_post_ble(self):
        self.ble_connect_btn.config(state="normal")
        self.ble_disconnect_btn.config(state="disabled", bg="#7f8c8d")
        self.ble_stream_start_btn.config(state="disabled")
        self.ble_stream_stop_btn.config(state="disabled")
        self.stop_animation()

    async def _send_ble_cmd(self, char_cmd):
        try:
            if self.ble_client:
                await self.ble_client.write_gatt_char(CHARACTERISTIC_UUID_RX, char_cmd.encode())
        except Exception as e:
            self.update_ble_ui_status(f"Error CMD: {str(e)}", "#c0392b")

    # =========================================================================
    # CONEXIÓN GOOGLE CLOUD: SUBIR A FHIR CON SERVICE ACCOUNT (PUT Y POST)
    # =========================================================================
    def upload_to_fhir(self):
        if self.raw_data_matrix is None:
            messagebox.showwarning("Advertencia",
                                   "No hay datos cargados para subir. Por favor carga un archivo primero.")
            return
        if not GOOGLE_AUTH_AVAILABLE:
            messagebox.showerror("Error", "Faltan las librerías de Google Cloud (google-auth).")
            return
        if not os.path.exists(ARCHIVO_LLAVE):
            messagebox.showerror("Error de Credenciales",
                                 f"No se encontró el archivo de credenciales:\n{ARCHIVO_LLAVE}\nAsegúrese de que esté en la misma carpeta que el programa.")
            return

        paciente_id = self.p_id_ent.get().strip()
        nombre = self.p_name_ent.get().strip()
        genero = self.p_gender_cb.get().strip()
        notas = self.p_notes_txt.get("1.0", tk.END).strip()

        if not paciente_id:
            messagebox.showerror("Error", "El ID del paciente es obligatorio.")
            return

        try:
            fs = float(self.fs_var.get())
        except ValueError:
            fs = 500.0

        raw_copy = self.raw_data_matrix.copy()
        num_channels = self.num_channels

        self.upload_btn.config(text="SUBIENDO...", state="disabled", bg="#95a5a6")

        def _worker():
            try:
                credentials = service_account.Credentials.from_service_account_file(ARCHIVO_LLAVE, scopes=SCOPES)
                credentials.refresh(Request())
                headers = {"Authorization": f"Bearer {credentials.token}", "Content-Type": "application/fhir+json"}

                patient_url = f"https://healthcare.googleapis.com/v1/projects/{PROJECT_ID}/locations/{LOCATION}/datasets/{DATASET_ID}/fhirStores/{FHIR_STORE_ID}/fhir/Patient/{paciente_id}"
                patient_payload = {"resourceType": "Patient", "id": paciente_id, "active": True}
                if nombre: patient_payload["name"] = [{"text": nombre}]
                if genero in ["male", "female", "other", "unknown"]: patient_payload["gender"] = genero

                res_patient = requests.put(patient_url, headers=headers, json=patient_payload)
                if res_patient.status_code not in [200, 201]:
                    self.root.after(0, lambda: messagebox.showerror("Error FHIR",
                                         f"Fallo al registrar al paciente.\nCódigo: {res_patient.status_code}\nDetalle: {res_patient.text}"))
                    return

                periodo_ms = 1000.0 / fs

                lista_componentes = []
                for i in range(num_channels):
                    datos_str = " ".join(raw_copy[i, :].astype(np.float32).astype(str))
                    componente = {
                        "code": {"text": f"Canal_{i + 1}"},
                        "valueSampledData": {
                            "origin": {"value": 0, "unit": "mV"},
                            "period": periodo_ms,
                            "dimensions": 1,
                            "data": datos_str
                        }
                    }
                    lista_componentes.append(componente)

                observacion = {
                    "resourceType": "Observation",
                    "status": "final",
                    "effectiveDateTime": datetime.now().isoformat() + "Z",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "8601-7", "display": "16-Lead EKG"}]},
                    "subject": {"reference": f"Patient/{paciente_id}"},
                    "component": lista_componentes
                }
                if notas: observacion["note"] = [{"text": notas}]

                obs_url = f"https://healthcare.googleapis.com/v1/projects/{PROJECT_ID}/locations/{LOCATION}/datasets/{DATASET_ID}/fhirStores/{FHIR_STORE_ID}/fhir/Observation"
                res_obs = requests.post(obs_url, headers=headers, json=observacion)

                if res_obs.status_code == 201:
                    fhir_id = res_obs.json().get('id', 'Desconocido')
                    self.root.after(0, lambda: messagebox.showinfo("Éxito", f"Paciente y ECG subidos correctamente.\nID Estudio: {fhir_id}"))
                else:
                    self.root.after(0, lambda: messagebox.showerror("Error de API", f"Código {res_obs.status_code}\n\nDetalle: {res_obs.text}"))

            except Exception as e:
                err_msg = str(e)
                self.root.after(0, lambda: messagebox.showerror("Error de Subida", f"Ocurrió un error al conectar:\n\n{err_msg}"))
            finally:
                self.root.after(0, lambda: self.upload_btn.config(text="⬆ SUBIR A CLOUD", state="normal", bg="#e67e22"))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # CONEXIÓN GOOGLE CLOUD: DESCARGAR DESDE FHIR CON SERVICE ACCOUNT (GET)
    # =========================================================================
    def download_from_fhir(self):
        if not GOOGLE_AUTH_AVAILABLE:
            messagebox.showerror("Error", "Faltan librerías google-auth.")
            return
        if not os.path.exists(ARCHIVO_LLAVE):
            messagebox.showerror("Error de Credenciales",
                                 f"No se encontró el archivo de credenciales:\n{ARCHIVO_LLAVE}\nAsegúrese de que esté en la misma carpeta que el programa.")
            return

        p_id = self.p_id_ent.get().strip()
        if not p_id:
            messagebox.showerror("Error", "Ingresa un ID de paciente en la pestaña para buscar sus estudios.")
            return

        self.download_btn.config(text="BUSCANDO...", state="disabled", bg="#95a5a6")

        def _worker():
            try:
                credentials = service_account.Credentials.from_service_account_file(ARCHIVO_LLAVE, scopes=SCOPES)
                credentials.refresh(Request())
                headers = {"Authorization": f"Bearer {credentials.token}", "Accept": "application/fhir+json"}

                search_url = f"https://healthcare.googleapis.com/v1/projects/{PROJECT_ID}/locations/{LOCATION}/datasets/{DATASET_ID}/fhirStores/{FHIR_STORE_ID}/fhir/Observation?subject=Patient/{p_id}"
                res = requests.get(search_url, headers=headers)

                if res.status_code != 200:
                    self.root.after(0, lambda: messagebox.showerror("Error API", f"Fallo al buscar en Cloud:\n{res.text}"))
                    return

                bundle = res.json()
                entries = bundle.get('entry', [])

                if not entries:
                    self.root.after(0, lambda: messagebox.showinfo("Sin resultados", f"No se encontraron estudios ECG para el paciente: {p_id}."))
                    return

                obs_valid = None
                for entry in reversed(entries):
                    resource = entry.get('resource', {})
                    if 'component' in resource and len(resource['component']) >= self.num_channels:
                        if 'valueSampledData' in resource['component'][0]:
                            obs_valid = resource
                            break

                if not obs_valid:
                    self.root.after(0, lambda: messagebox.showinfo("Sin resultados",
                                                                  "El paciente tiene registros, pero ninguno contiene datos de ECG crudos válidos."))
                    return

                matriz_reconstruida = []
                fs_detectado = 500.0

                for comp in obs_valid['component']:
                    sampled_data = comp['valueSampledData']
                    datos_str = sampled_data['data']
                    period_ms = sampled_data.get('period', 2.0)
                    fs_detectado = 1000.0 / period_ms
                    canal_array = np.fromstring(datos_str, dtype=float, sep=' ')
                    matriz_reconstruida.append(canal_array)

                notas_texto = ""
                notas = obs_valid.get('note', [])
                if notas:
                    notas_texto = notas[0].get('text', '')

                def _apply_downloaded_data():
                    self.stop_animation()
                    self.is_ble_mode = False
                    self.current_row = 0

                    self.raw_data_matrix = np.array(matriz_reconstruida)
                    self.data_matrix = self.raw_data_matrix.copy()
                    self.num_channels = self.raw_data_matrix.shape[0]

                    self.fs_var.set(str(int(fs_detectado)))

                    self._normalize_data()
                    self._initialize_dynamic_elements()
                    self._draw_temporal_grid()
                    self._draw_polar_grid()

                    self.timeline_scale.config(to=self.data_matrix.shape[1] - 1)
                    self._is_updating_slider = True
                    self.timeline_scale.set(0)
                    self._is_updating_slider = False

                    self._update_polar_graph()
                    self._update_temporal_graph()
                    self._force_update_zooms()

                    self.current_filename = f"Cloud_FHIR_{p_id}"
                    self.root.title(f"Visualizador Multicanal PRO - 16 Canales ({self.current_filename})")

                    self.p_notes_txt.delete("1.0", tk.END)
                    if notas_texto:
                        self.p_notes_txt.insert(tk.END, notas_texto)

                    messagebox.showinfo("Éxito",
                                        f"Estudio descargado correctamente de Google Cloud.\n\nFrecuencia original detectada: {fs_detectado} Hz")

                self.root.after(0, _apply_downloaded_data)

            except Exception as e:
                err_msg = str(e)
                self.root.after(0, lambda: messagebox.showerror("Error de Procesamiento",
                                                                 f"Fallo al procesar los datos devueltos por la API:\n{err_msg}"))
            finally:
                self.root.after(0, lambda: self.download_btn.config(text="⬇ DESCARGAR", state="normal", bg="#8e44ad"))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # DIBUJO DE CUADRÍCULAS (Temporales y Polares)
    # =========================================================================
    def _draw_temporal_grid(self):
        self.canvas_temporal.delete("grid")
        spacing = self.temporal_height / self.num_channels
        for i in range(self.num_channels + 1):
            y = i * spacing
            self.canvas_temporal.create_line(0, y, self.temporal_width, y, fill="#2c3e50", tags="grid")

    def _draw_polar_grid(self):
        self.canvas_polar.delete("grid_lines")
        self.canvas_polar.delete("grid_labels")
        radius = 180
        label_radius = radius + 15
        angles = np.linspace(0, 2 * np.pi, self.num_channels, endpoint=False)

        for i in range(self.num_channels):
            x_line = self.center_x - radius * np.sin(angles[i])
            y_line = self.center_y - radius * np.cos(angles[i])
            self.canvas_polar.create_line(self.center_x, self.center_y, x_line, y_line, fill="#ecf0f1",
                                          tags="grid_lines")

            angle_deg = i * 22.5
            x_label = self.center_x - label_radius * np.sin(angles[i])
            y_label = self.center_y - label_radius * np.cos(angles[i])
            self.canvas_polar.create_text(x_label, y_label, text=f"{angle_deg:g}°", fill="#7f8c8d",
                                          font=("Arial", 8, "bold"), tags="grid_labels")

        num_smooth_points = 200
        smooth_angles = np.linspace(0, 2 * np.pi, num_smooth_points)
        zero_pts = []
        for angle in smooth_angles:
            r = radius * 0.5
            x = self.center_x - r * np.sin(angle)
            y = self.center_y - r * np.cos(angle)
            zero_pts.extend([x, y])

        self.canvas_polar.create_polygon(zero_pts, outline='#3498db', fill='', dash=(2, 2), width=1.0,
                                         tags="grid_lines")

    def _initialize_dynamic_elements(self):
        self.canvas_temporal.delete("data_line", "analysis_window", "hr_text")
        self.canvas_polar.delete("lines", "trail")
        self.temporal_line_ids.clear()

        self.polar_trail_ids.clear()
        for i in range(self.max_trail_length):
            lines = []
            for ch in range(self.num_channels):
                lines.append(self.canvas_polar.create_line(0, 0, 0, 0, fill='', width=1, tags="trail"))
            self.polar_trail_ids.append(lines)

        self.polar_polygon_lines = []
        for ch in range(self.num_channels):
            line_id = self.canvas_polar.create_line(0, 0, 0, 0, fill='', width=2, tags="lines")
            self.polar_polygon_lines.append(line_id)

        for ch in range(self.num_channels):
            color = self.colors[ch % len(self.colors)]
            line_id = self.canvas_temporal.create_line(0, 0, 0, 0, fill=color, width=1, tags="data_line")
            self.temporal_line_ids.append(line_id)

        self.analysis_window_id = self.canvas_temporal.create_rectangle(0, 0, 0, 0, outline="red", width=2,
                                                                        tags="analysis_window")
        self.hr_text_id = self.canvas_temporal.create_text(self.temporal_width - 15, 20, text="", anchor="ne",
                                                           font=("Arial", 16, "bold"), fill="#e74c3c", tags="hr_text")

    # =========================================================================
    # CARGA LOCAL Y NORMALIZACIÓN CORREGIDA (CERO FÍSICO)
    # =========================================================================
    def load_data(self):
        file_path = filedialog.askopenfilename(filetypes=[("Data Files", "*.csv *.TXT")])
        if not file_path: return

        try:
            self.stop_animation()
            self.is_ble_mode = False
            self.current_row = 0
            self.current_filename = os.path.basename(file_path)
            self.root.title(f"Visualizador Multicanal PRO - 16 Canales ({self.current_filename})")

            if file_path.upper().endswith('.CSV'):
                df = pd.read_csv(file_path)
                if "Canal_1" in df.columns and len(df.columns) == self.num_channels:
                    self.data_matrix = df.values.T
                else:
                    data = pd.read_csv(file_path, header=1).values
                    self.data_matrix = data[:, 1:].T
            else:
                with open(file_path, 'rb') as f:
                    data_raw = np.fromfile(f, dtype=np.uint16)
                data_scaled = (data_raw.astype(np.float64) - 32768) * 0.195e-6
                self.data_matrix = data_scaled[:(len(data_scaled) // 16) * 16].reshape(-1, 16).T

            self.num_channels = self.data_matrix.shape[0]
            self.raw_data_matrix = self.data_matrix.copy()
            self._normalize_data()

            self._draw_temporal_grid()
            self._draw_polar_grid()
            self._initialize_dynamic_elements()

            self.timeline_scale.config(to=self.data_matrix.shape[1] - 1)
            self._is_updating_slider = True
            self.timeline_scale.set(0)
            self._is_updating_slider = False

            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()

            print(f"Cargados {self.num_channels} canales.")
        except Exception as e:
            messagebox.showerror("Error de carga", f"No se pudo cargar el archivo:\n{e}")

    def _normalize_data(self):
        # Normalización Simétrica Absoluta: 0 físico -> 0 normalizado
        max_abs = np.max(np.abs(self.data_matrix), axis=1, keepdims=True)
        self.data_matrix = self.data_matrix / (max_abs + 1e-9)

    # =========================================================================
    # FUNCIONES DE PROCESAMIENTO / CORRECCIÓN
    # =========================================================================
    def apply_highpass_filter(self):
        if self.raw_data_matrix is None: return
        try:
            fs = float(self.fs_var.get())
            fc = float(self.hp_fc_var.get())
            order = int(self.hp_order_var.get())

            if fc >= fs / 2.0:
                raise ValueError(f"La frecuencia de corte ({fc}Hz) debe ser menor a Nyquist ({fs / 2.0}Hz).")

            sos = butter(order, fc, btype='highpass', fs=fs, output='sos')

            for ch in range(self.num_channels):
                self.raw_data_matrix[ch, :] = sosfiltfilt(sos, self.raw_data_matrix[ch, :])

            self.data_matrix = self.raw_data_matrix.copy()
            self._normalize_data()
            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()
            messagebox.showinfo("Corrección Aplicada", f"Se aplicó el filtro Pasa-Altas ({fc} Hz) correctamente.")
        except Exception as e:
            messagebox.showerror("Error de Filtro", f"Hubo un error matemático:\n{e}")

    def apply_notch_filter(self):
        if self.raw_data_matrix is None: return
        try:
            fs = float(self.fs_var.get())
            f0 = 60.0
            bw = float(self.bw_var.get())
            order = int(self.order_var.get())
            lowcut = f0 - (bw / 2.0)
            highcut = f0 + (bw / 2.0)
            sos = butter(order, [lowcut, highcut], btype='bandstop', fs=fs, output='sos')

            for ch in range(self.num_channels):
                self.raw_data_matrix[ch, :] = sosfiltfilt(sos, self.raw_data_matrix[ch, :])

            self.data_matrix = self.raw_data_matrix.copy()
            self._normalize_data()
            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()
            messagebox.showinfo("Filtro Aplicado", "Se aplicó el filtro Bandstop correctamente.")
        except Exception as e:
            messagebox.showerror("Error de Filtro", f"Hubo un error matemático:\n{e}")

    def apply_moving_average_filter(self):
        if self.raw_data_matrix is None: return
        try:
            window_size = int(self.ma_window_var.get())
            if window_size < 2:
                raise ValueError("El tamaño de ventana debe ser mayor o igual a 2.")

            kernel = np.ones(window_size) / window_size
            for ch in range(self.num_channels):
                self.raw_data_matrix[ch, :] = np.convolve(self.raw_data_matrix[ch, :], kernel, mode='same')

            self.data_matrix = self.raw_data_matrix.copy()
            self._normalize_data()
            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()
            messagebox.showinfo("Filtro Aplicado", f"Filtro promediador (n={window_size}) aplicado.")
        except ValueError as ve:
            messagebox.showerror("Error de Valor", f"Asegúrate de ingresar un número entero válido.\nDetalle: {ve}")
        except Exception as e:
            messagebox.showerror("Error de Filtro", f"Hubo un error matemático:\n{e}")

    def interpolate_channel(self):
        if self.raw_data_matrix is None: return
        try:
            ch_input = int(self.channel_to_correct_var.get())
            if not 1 <= ch_input <= self.num_channels: raise ValueError
        except ValueError:
            messagebox.showerror("Error", f"Ingresa un número válido (1 a {self.num_channels}).")
            return

        ch_idx = ch_input - 1
        prev_idx = (ch_idx - 1) % self.num_channels
        next_idx = (ch_idx + 1) % self.num_channels

        self.raw_data_matrix[ch_idx, :] = (self.raw_data_matrix[prev_idx, :] + self.raw_data_matrix[next_idx, :]) / 2.0

        self.data_matrix = self.raw_data_matrix.copy()
        self._normalize_data()
        self._update_polar_graph()
        self._update_temporal_graph()
        self._force_update_zooms()
        messagebox.showinfo("Canal Corregido", f"Canal {ch_input} interpolado exitosamente.")

    def rotate_90_left(self):
        if self.raw_data_matrix is None: return
        self.raw_data_matrix = np.roll(self.raw_data_matrix, shift=4, axis=0)
        self.data_matrix = self.raw_data_matrix.copy()
        self._normalize_data()
        self._update_polar_graph()
        self._update_temporal_graph()
        self._force_update_zooms()

    def _calculate_and_draw_hr(self):
        if self.raw_data_matrix is None: return
        try:
            fs = float(self.fs_var.get())
            if fs <= 0: fs = 500.0
        except ValueError:
            fs = 500.0

        try:
            ch_idx = int(self.hr_channel_var.get()) - 1
        except ValueError:
            ch_idx = 0

        if not (0 <= ch_idx < self.num_channels): ch_idx = 0

        half_win = int(fs * 2.5)
        start_idx = max(0, self.current_row - half_win)
        end_idx = min(self.raw_data_matrix.shape[1], self.current_row + half_win)

        signal = self.raw_data_matrix[ch_idx, start_idx:end_idx].copy()
        if len(signal) < int(fs * 1.0):
            self.canvas_temporal.itemconfig(self.hr_text_id, text=f"❤ Sin datos (CH {ch_idx + 1})")
            return

        std_val = np.std(signal)
        if std_val < 1e-9:
            self.canvas_temporal.itemconfig(self.hr_text_id, text=f"❤ Señal Plana (CH {ch_idx + 1})")
            return

        signal_norm = (signal - np.mean(signal)) / std_val
        signal_sq = signal_norm ** 2

        min_dist = int(fs * 0.3)
        peaks, _ = find_peaks(signal_sq, distance=min_dist, prominence=1.5)

        if len(peaks) >= 2:
            rr_intervals = np.diff(peaks) / fs
            mean_rr = np.mean(rr_intervals)
            if mean_rr > 0:
                bpm = 60.0 / mean_rr
                if 30 <= bpm <= 220:
                    self.canvas_temporal.itemconfig(self.hr_text_id, text=f"❤ {int(bpm)} BPM (CH {ch_idx + 1})")
                else:
                    self.canvas_temporal.itemconfig(self.hr_text_id, text=f"❤ -- BPM (CH {ch_idx + 1})")
        else:
            self.canvas_temporal.itemconfig(self.hr_text_id, text=f"❤ Buscando... (CH {ch_idx + 1})")

    def _force_update_zooms(self):
        self._update_zoom_graph()
        self._update_raw_zoom_graph()
        self._update_single_channel_graph()

    # =========================================================================
    # LUPA: ZOOM CANAL INDIVIDUAL (SUPERZOOM CON ESCALA L)
    # =========================================================================
    def open_single_channel_window(self, event, ch_idx):
        if self.data_matrix is None: return

        if self.single_ch_win is not None and self.single_ch_win.winfo_exists():
            self.single_ch_idx = ch_idx
            grados = ch_idx * 22.5
            self.single_ch_win.title(f"Análisis Aislado: Canal {ch_idx + 1} ({grados}°) - {self.current_filename}")
            self.single_ch_win.lift()
            self._update_single_channel_graph()
            return

        self.single_ch_idx = ch_idx
        grados = ch_idx * 22.5

        self.single_ch_win = Toplevel(self.root)
        self.single_ch_win.title(f"Análisis Aislado: Canal {ch_idx + 1} ({grados}°) - {self.current_filename}")
        self.single_ch_win.geometry("900x450")
        self.single_ch_win.configure(bg="#e0e0e0")

        control_frame = Frame(self.single_ch_win, bg="#e0e0e0")
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)

        btn_text = "PAUSAR ⏸" if self.animation_running else "INICIAR ▶"
        btn_bg = "#e74c3c" if self.animation_running else "#2ecc71"
        self.single_ch_play_btn = Button(control_frame, text=btn_text, bg=btn_bg, fg="white", font=("Arial", 9, "bold"),
                                         command=self.toggle_animation, width=15)
        self.single_ch_play_btn.pack(side=tk.LEFT, padx=10)

        self.single_ch_canvas = Canvas(self.single_ch_win, bg="white", highlightthickness=0)
        self.single_ch_canvas.pack(fill=tk.BOTH, expand=True, padx=20, pady=10)

        grid_spacing = 20
        major_grid = 100
        for i in range(0, 4000, grid_spacing):
            is_major = (i % major_grid == 0)
            line_color = "#ff9999" if is_major else "#ffe6e6"
            line_width = 1.0 if is_major else 0.5
            self.single_ch_canvas.create_line(i, 0, i, 2000, fill=line_color, width=line_width)
            self.single_ch_canvas.create_line(0, i, 4000, i, fill=line_color, width=line_width)

        self.single_ch_zeroline_id = self.single_ch_canvas.create_line(0, 0, 0, 0, fill="#3498db", dash=(4, 4),
                                                                       width=1.5, state='hidden')
        self.single_ch_line_id = self.single_ch_canvas.create_line(0, 0, 0, 0, fill="black", width=0.5)

        self.single_ch_scale_v = self.single_ch_canvas.create_line(0, 0, 0, 0, fill="black", width=2.0)
        self.single_ch_scale_h = self.single_ch_canvas.create_line(0, 0, 0, 0, fill="black", width=2.0)
        self.single_ch_scale_tick = self.single_ch_canvas.create_line(0, 0, 0, 0, fill="black", width=2.0)

        self.single_ch_scale_text_v = self.single_ch_canvas.create_text(0, 0, text="0.5 mV", anchor="e",
                                                                        font=("Arial", 11, "bold"), fill="black")
        self.single_ch_scale_text_h = self.single_ch_canvas.create_text(0, 0, text="", anchor="n",
                                                                        font=("Arial", 11, "bold"), fill="black")

        self.single_ch_win.update_idletasks()
        self._update_single_channel_graph()

    def _update_single_channel_graph(self):
        if self.single_ch_win is None or not self.single_ch_win.winfo_exists(): return
        if self.raw_data_matrix is None or self.single_ch_idx < 0: return

        c_w = self.single_ch_canvas.winfo_width()
        c_h = self.single_ch_canvas.winfo_height()
        if c_w < 10: c_w = 900
        if c_h < 10: c_h = 400

        base_win = self.temporal_window_scale.get()
        zoom_win_samples = int(base_win * (c_w / 250.0))

        start_idx = max(0, self.current_row - zoom_win_samples // 2)
        end_idx = min(self.current_row + zoom_win_samples // 2, self.raw_data_matrix.shape[1])
        chunk_raw = self.raw_data_matrix[self.single_ch_idx, start_idx:end_idx]

        if len(chunk_raw) == 0: return

        center_y = c_h / 2
        pixels_per_mV = 100.0 / 0.5

        try:
            manual_offset_mV = float(
                getattr(self, 'raw_zoom_offset_scale', None) and self.raw_zoom_offset_scale.get() or 0.0)
        except (ValueError, AttributeError):
            manual_offset_mV = 0.0

        y_data_mV = chunk_raw * 1000.0
        y_vals = center_y - ((y_data_mV + manual_offset_mV) * pixels_per_mV)

        x_scale = c_w / float(len(chunk_raw))
        x_vals = np.arange(len(y_vals)) * x_scale

        points = np.empty((x_vals.size + y_vals.size,), dtype=x_vals.dtype)
        points[0::2] = x_vals
        points[1::2] = y_vals

        self.single_ch_canvas.coords(self.single_ch_line_id, *points.tolist())

        show_base = 'normal' if self.show_baseline_var.get() else 'hidden'
        self.single_ch_canvas.itemconfig(self.single_ch_zeroline_id, state=show_base)
        self.single_ch_canvas.coords(self.single_ch_zeroline_id, 0, center_y, c_w, center_y)

        try:
            fs = float(self.fs_var.get())
            if fs <= 0: fs = 500.0
        except ValueError:
            fs = 500.0

        ms_per_pixel = ((zoom_win_samples / float(c_w)) / fs) * 1000.0
        time_100px = ms_per_pixel * 100.0

        x_corner = c_w - 30
        y_corner = c_h - 30

        self.single_ch_canvas.coords(self.single_ch_scale_v, x_corner, y_corner - 100, x_corner, y_corner)
        self.single_ch_canvas.coords(self.single_ch_scale_h, x_corner - 100, y_corner, x_corner, y_corner)
        self.single_ch_canvas.coords(self.single_ch_scale_tick, x_corner - 100, y_corner - 5, x_corner - 100,
                                     y_corner + 5,
                                     x_corner - 100, y_corner, x_corner, y_corner,
                                     x_corner, y_corner, x_corner, y_corner - 100,
                                     x_corner - 5, y_corner - 100, x_corner + 5, y_corner - 100)

        self.single_ch_canvas.coords(self.single_ch_scale_text_v, x_corner - 10, y_corner - 50)
        self.single_ch_canvas.coords(self.single_ch_scale_text_h, x_corner - 50, y_corner + 15)
        self.single_ch_canvas.itemconfig(self.single_ch_scale_text_h, text=f"{time_100px:.1f} ms")

    # =========================================================================
    # VENTANA 1: ZOOM AUTO
    # =========================================================================
    def open_zoom_window(self):
        if self.data_matrix is None: return
        if self.zoom_win is not None and self.zoom_win.winfo_exists():
            self.zoom_win.lift()
            return

        self.zoom_win = Toplevel(self.root)
        title_str = "Detalle de Canales ECG - Zoom Auto"
        if self.current_filename:
            title_str += f" [{self.current_filename}]"
        self.zoom_win.title(title_str)
        self.zoom_win.geometry("1650x880")
        self.zoom_win.configure(bg="#e0e0e0")

        control_frame = Frame(self.zoom_win, bg="#e0e0e0")
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)

        btn_text = "PAUSAR ⏸" if self.animation_running else "INICIAR ▶"
        btn_bg = "#e74c3c" if self.animation_running else "#2ecc71"
        self.zoom_play_btn = Button(control_frame, text=btn_text, bg=btn_bg, fg="white", font=("Arial", 9, "bold"),
                                    command=self.toggle_animation, width=15)
        self.zoom_play_btn.pack(side=tk.LEFT, padx=10)

        legend_frame = Frame(self.zoom_win, bg="#e0e0e0")
        legend_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)
        self.zoom_legend_label = Label(legend_frame, text="", bg="#e0e0e0", fg="#c0392b", font=("Arial", 11, "bold"))
        self.zoom_legend_label.pack()

        grid_frame = Frame(self.zoom_win, bg="#e0e0e0")
        grid_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.zoom_canvases.clear()
        self.zoom_line_ids.clear()
        self.zoom_rect_ids.clear()
        self.zoom_scale_texts.clear()
        self.zoom_scale_bars.clear()
        self.zoom_zerolines.clear()

        for r in range(4):
            grid_frame.grid_rowconfigure(r, weight=1)
            for c in range(4):
                grid_frame.grid_columnconfigure(c, weight=1)
                ch = r * 4 + c
                if ch >= self.num_channels: break

                cell_frame = Frame(grid_frame, bg="white", bd=2, relief="ridge")
                cell_frame.grid(row=r, column=c, padx=5, pady=5, sticky="nsew")
                grados = ch * 22.5
                Label(cell_frame, text=f"{grados}° (CH {ch + 1})", bg="white", fg="black",
                      font=("Arial", 11, "bold")).pack(side=tk.TOP, pady=2)

                c_w, c_h = 375, 150
                sub_canvas = Canvas(cell_frame, width=c_w, height=c_h, bg="white", highlightthickness=0, cursor="hand2")
                sub_canvas.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

                sub_canvas.bind("<Button-1>", lambda event, ch_idx=ch: self.open_single_channel_window(event, ch_idx))

                grid_spacing = 10
                major_grid = 50
                for i in range(0, 1500, grid_spacing):
                    is_major = (i % major_grid == 0)
                    line_color = "#ff9999" if is_major else "#ffe6e6"
                    line_width = 1.0 if is_major else 0.5
                    sub_canvas.create_line(i, 0, i, 1500, fill=line_color, width=line_width)
                    sub_canvas.create_line(0, i, 1500, i, fill=line_color, width=line_width)

                self.zoom_canvases.append(sub_canvas)

                z_id = sub_canvas.create_line(0, 0, 0, 0, fill="#3498db", dash=(4, 4), width=1.5, state='hidden')
                self.zoom_zerolines.append(z_id)

                l_id = sub_canvas.create_line(0, 0, 0, 0, fill="black", width=0.5)
                r_id = sub_canvas.create_rectangle(0, 0, 0, 0, outline="#cc0000", width=2.0)

                x_bar = 360
                y_top = 100
                y_bot = 150
                b1 = sub_canvas.create_line(x_bar, y_top, x_bar, y_bot, fill="black", width=2.0)
                b2 = sub_canvas.create_line(x_bar - 4, y_top, x_bar + 4, y_top, fill="black", width=2.0)
                b3 = sub_canvas.create_line(x_bar - 4, y_bot, x_bar + 4, y_bot, fill="black", width=2.0)
                t_id = sub_canvas.create_text(x_bar - 8, 125, text="0.0 mV", anchor="e", font=("Arial", 9, "bold"),
                                              fill="black")

                self.zoom_line_ids.append(l_id)
                self.zoom_rect_ids.append(r_id)
                self.zoom_scale_bars.append((b1, b2, b3))
                self.zoom_scale_texts.append(t_id)

        self._update_zoom_graph()

    def _update_zoom_graph(self):
        if self.zoom_win is None or not self.zoom_win.winfo_exists(): return
        if self.data_matrix is None: return

        base_win = self.temporal_window_scale.get()
        c_w, c_h = 375, 150
        zoom_win_samples = int(base_win * 1.5)

        start_idx = max(0, self.current_row - zoom_win_samples // 2)
        end_idx = min(self.current_row + zoom_win_samples // 2, self.data_matrix.shape[1])
        chunk = self.data_matrix[:, start_idx:end_idx]

        if chunk.size == 0: return
        self.zoom_win.title(f"Detalle de Canales ECG - AUTO (Ventana Zoom: {start_idx} - {end_idx})")
        zoom_factor = self.vertical_zoom_scale.get()
        center_y = c_h / 2

        try:
            fs = float(self.fs_var.get())
            if fs <= 0: fs = 500.0
        except ValueError:
            fs = 500.0

        ms_per_pixel = ((zoom_win_samples / float(c_w)) / fs) * 1000.0
        time_10px = ms_per_pixel * 10.0
        time_50px = ms_per_pixel * 50.0

        legend_text = f"⏱️ ESCALA DE TIEMPO (Intacta):  1 Cuadro Pequeño = {time_10px:.1f} ms   |   1 Cuadro Grande = {time_50px:.1f} ms"
        if hasattr(self, 'zoom_legend_label') and self.zoom_legend_label.winfo_exists():
            self.zoom_legend_label.config(text=legend_text)

        show_base = 'normal' if self.show_baseline_var.get() else 'hidden'
        show_red_win = 'normal' if self.show_red_window_var.get() else 'hidden'
        x_scale = c_w / float(zoom_win_samples)

        for ch in range(self.num_channels):
            if ch >= len(self.zoom_canvases): break

            y_data = chunk[ch, :]
            y_vals = center_y - (y_data * zoom_factor * (center_y * 0.8))
            x_vals = np.arange(len(y_vals)) * x_scale
            points = np.empty((x_vals.size + y_vals.size,), dtype=x_vals.dtype)
            points[0::2] = x_vals
            points[1::2] = y_vals

            self.zoom_canvases[ch].coords(self.zoom_line_ids[ch], *points.tolist())

            sample_w = self.sample_width_scale.get()
            rel_pos = self.current_row - start_idx
            ax_start = max(0, (rel_pos - sample_w) * x_scale)
            ax_end = rel_pos * x_scale

            self.zoom_canvases[ch].coords(self.zoom_rect_ids[ch], ax_start, 0, ax_end, c_h)
            self.zoom_canvases[ch].itemconfig(self.zoom_rect_ids[ch], state=show_red_win)

            self.zoom_canvases[ch].itemconfig(self.zoom_zerolines[ch], state=show_base)
            self.zoom_canvases[ch].coords(self.zoom_zerolines[ch], 0, center_y, c_w, center_y)

            ptp = np.max(self.raw_data_matrix[ch, :]) - np.min(self.raw_data_matrix[ch, :])
            if ptp == 0: ptp = 1e-9
            val_50px = (50.0 / (zoom_factor * center_y * 0.8)) * (ptp / 2.0)
            val_mV = val_50px * 1000.0

            if val_mV < 0.1:
                label_str = f"{val_mV * 1000.0:.1f} µV"
            else:
                label_str = f"{val_mV:.2f} mV"
            self.zoom_canvases[ch].itemconfig(self.zoom_scale_texts[ch], text=label_str)

    # =========================================================================
    # VENTANA 2: ZOOM ABSOLUTO PURISTA
    # =========================================================================
    def open_raw_zoom_window(self):
        if self.raw_data_matrix is None: return

        if self.raw_zoom_win is not None and self.raw_zoom_win.winfo_exists():
            self.raw_zoom_win.lift()
            return

        self.raw_zoom_win = Toplevel(self.root)
        title_str = "Detalle de Canales ECG - Escala Absoluta (0.5 mV Fijos)"
        if self.current_filename:
            title_str += f" ({self.current_filename})"
        self.raw_zoom_win.title(title_str)
        self.raw_zoom_win.geometry("1650x880")
        self.raw_zoom_win.configure(bg="#e0e0e0")

        control_frame = Frame(self.raw_zoom_win, bg="#e0e0e0")
        control_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)

        btn_text = "PAUSAR ⏸" if self.animation_running else "INICIAR ▶"
        btn_bg = "#e74c3c" if self.animation_running else "#2ecc71"
        self.raw_zoom_play_btn = Button(control_frame, text=btn_text, bg=btn_bg, fg="white", font=("Arial", 9, "bold"),
                                        command=self.toggle_animation, width=15)
        self.raw_zoom_play_btn.pack(side=tk.LEFT, padx=10)

        self.raw_zoom_offset_scale = Scale(control_frame, from_=20.0, to=-20.0, resolution=0.1,
                                           orient=tk.HORIZONTAL, length=400,
                                           label="Ajuste de Offset Manual (mV)",
                                           bg="#e0e0e0", highlightthickness=0,
                                           command=lambda val: self._update_raw_zoom_graph())
        self.raw_zoom_offset_scale.set(0.0)
        self.raw_zoom_offset_scale.pack(side=tk.LEFT, padx=20)

        legend_frame = Frame(self.raw_zoom_win, bg="#e0e0e0")
        legend_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)
        self.raw_zoom_legend_label = Label(legend_frame, text="", bg="#e0e0e0", fg="#8e44ad",
                                           font=("Arial", 11, "bold"))
        self.raw_zoom_legend_label.pack()

        grid_frame = Frame(self.raw_zoom_win, bg="#e0e0e0")
        grid_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.raw_zoom_canvases.clear()
        self.raw_zoom_line_ids.clear()
        self.raw_zoom_rect_ids.clear()
        self.raw_zoom_zerolines.clear()

        for r in range(4):
            grid_frame.grid_rowconfigure(r, weight=1)
            for c in range(4):
                grid_frame.grid_columnconfigure(c, weight=1)
                ch = r * 4 + c
                if ch >= self.num_channels: break

                cell_frame = Frame(grid_frame, bg="white", bd=2, relief="ridge")
                cell_frame.grid(row=r, column=c, padx=5, pady=5, sticky="nsew")

                grados = ch * 22.5
                Label(cell_frame, text=f"{grados}° (CH {ch + 1})", bg="white", fg="black",
                      font=("Arial", 11, "bold")).pack(side=tk.TOP, pady=2)

                c_w, c_h = 375, 150
                sub_canvas = Canvas(cell_frame, width=c_w, height=c_h, bg="white", highlightthickness=0, cursor="hand2")
                sub_canvas.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

                sub_canvas.bind("<Button-1>", lambda event, ch_idx=ch: self.open_single_channel_window(event, ch_idx))

                grid_spacing = 10
                major_grid = 50
                for i in range(0, 1500, grid_spacing):
                    is_major = (i % major_grid == 0)
                    line_color = "#ff9999" if is_major else "#ffe6e6"
                    line_width = 1.0 if is_major else 0.5
                    sub_canvas.create_line(i, 0, i, 1500, fill=line_color, width=line_width)
                    sub_canvas.create_line(0, i, 1500, i, fill=line_color, width=line_width)

                self.raw_zoom_canvases.append(sub_canvas)

                z_id = sub_canvas.create_line(0, 0, 0, 0, fill="#3498db", dash=(4, 4), width=1.5, state='hidden')
                self.raw_zoom_zerolines.append(z_id)

                l_id = sub_canvas.create_line(0, 0, 0, 0, fill="black", width=0.5)
                r_id = sub_canvas.create_rectangle(0, 0, 0, 0, outline="#cc0000", width=2.0)

                x_bar = 360
                y_top = 100
                y_bot = 150
                sub_canvas.create_line(x_bar, y_top, x_bar, y_bot, fill="black", width=2.0)
                sub_canvas.create_line(x_bar - 4, y_top, x_bar + 4, y_top, fill="black", width=2.0)
                sub_canvas.create_line(x_bar - 4, y_bot, x_bar + 4, y_bot, fill="black", width=2.0)
                sub_canvas.create_text(x_bar - 8, 125, text="0.5 mV", anchor="e", font=("Arial", 9, "bold"),
                                       fill="black")

                self.raw_zoom_line_ids.append(l_id)
                self.raw_zoom_rect_ids.append(r_id)

        self._update_raw_zoom_graph()

    def _update_raw_zoom_graph(self):
        if self.raw_zoom_win is None or not self.raw_zoom_win.winfo_exists(): return
        if self.raw_data_matrix is None: return

        base_win = self.temporal_window_scale.get()
        c_w, c_h = 375, 150
        zoom_win_samples = int(base_win * 1.5)

        start_idx = max(0, self.current_row - zoom_win_samples // 2)
        end_idx = min(self.current_row + zoom_win_samples // 2, self.raw_data_matrix.shape[1])
        chunk_raw = self.raw_data_matrix[:, start_idx:end_idx]
        if chunk_raw.size == 0: return

        title_str = f"Detalle de Canales ECG - ABSOLUTO (Ventana Zoom: {start_idx} - {end_idx})"
        if self.current_filename:
            title_str += f" [{self.current_filename}]"
        self.raw_zoom_win.title(title_str)

        center_y = c_h / 2

        try:
            fs = float(self.fs_var.get())
            if fs <= 0: fs = 500.0
        except ValueError:
            fs = 500.0

        try:
            manual_offset_mV = float(self.raw_zoom_offset_scale.get())
        except (ValueError, AttributeError):
            manual_offset_mV = 0.0

        ms_per_pixel = ((zoom_win_samples / float(c_w)) / fs) * 1000.0
        time_10px = ms_per_pixel * 10.0
        time_50px = ms_per_pixel * 50.0

        legend_text = f"⏱️ ESCALA (Intacta): Eje X (Cuadro= {time_50px:.1f} ms) | Eje Y (Cuadro= 0.5 mV)"
        if hasattr(self, 'raw_zoom_legend_label') and self.raw_zoom_legend_label.winfo_exists():
            self.raw_zoom_legend_label.config(text=legend_text)

        pixels_per_mV = 50.0 / 0.5
        show_base = 'normal' if self.show_baseline_var.get() else 'hidden'
        show_red_win = 'normal' if self.show_red_window_var.get() else 'hidden'

        for ch in range(self.num_channels):
            if ch >= len(self.raw_zoom_canvases): break

            y_data_mV = chunk_raw[ch, :] * 1000.0
            y_vals = center_y - ((y_data_mV + manual_offset_mV) * pixels_per_mV)
            x_scale = c_w / (len(y_data_mV) if len(y_data_mV) > 1 else 2)
            x_vals = np.arange(len(y_vals)) * x_scale

            points = np.empty((x_vals.size + y_vals.size,), dtype=x_vals.dtype)
            points[0::2] = x_vals
            points[1::2] = y_vals

            self.raw_zoom_canvases[ch].coords(self.raw_zoom_line_ids[ch], *points.tolist())

            sample_w = self.sample_width_scale.get()
            rel_pos = self.current_row - start_idx
            ax_start = max(0, (rel_pos - sample_w) * x_scale)
            ax_end = rel_pos * x_scale

            self.raw_zoom_canvases[ch].coords(self.raw_zoom_rect_ids[ch], ax_start, 0, ax_end, c_h)
            self.raw_zoom_canvases[ch].itemconfig(self.raw_zoom_rect_ids[ch], state=show_red_win)

            self.raw_zoom_canvases[ch].itemconfig(self.raw_zoom_zerolines[ch], state=show_base)
            self.raw_zoom_canvases[ch].coords(self.raw_zoom_zerolines[ch], 0, center_y, c_w, center_y)

    def export_csv(self):
        if self.raw_data_matrix is None: return
        file_path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("Archivos CSV", "*.csv")],
                                                 title="Guardar exportados")
        if not file_path: return

        try:
            was_running = self.animation_running
            self.stop_animation()
            column_names = [f"Canal_{i + 1}" for i in range(self.num_channels)]
            df = pd.DataFrame(self.raw_data_matrix.T, columns=column_names)
            df.to_csv(file_path, index=False)
            messagebox.showinfo("Exportación Exitosa",
                                f"Se exportaron {df.shape[0]} muestras de {self.num_channels} canales.")
            if was_running: self.start_animation()
        except Exception as e:
            messagebox.showerror("Error", f"Error al guardar:\n{e}")

    # =========================================================================
    # LÓGICA DEL BOTÓN ÚNICO SINCRONIZADO Y ANIMACIÓN
    # =========================================================================
    def toggle_animation(self):
        if self.data_matrix is None:
            messagebox.showwarning("Advertencia", "Primero debes cargar un archivo o conectar el BLE.")
            return
        if self.animation_running:
            self.stop_animation()
        else:
            self.start_animation()

    def start_animation(self):
        if self.data_matrix is not None and not self.animation_running:
            self.animation_running = True

            if hasattr(self, 'play_pause_btn') and self.play_pause_btn.winfo_exists(): self.play_pause_btn.config(
                text="PAUSAR ⏸", bg="#e74c3c")
            if hasattr(self, 'zoom_play_btn') and self.zoom_play_btn.winfo_exists(): self.zoom_play_btn.config(
                text="PAUSAR ⏸", bg="#e74c3c")
            if hasattr(self,
                       'raw_zoom_play_btn') and self.raw_zoom_play_btn.winfo_exists(): self.raw_zoom_play_btn.config(
                text="PAUSAR ⏸", bg="#e74c3c")
            if hasattr(self,
                       'single_ch_play_btn') and self.single_ch_play_btn.winfo_exists(): self.single_ch_play_btn.config(
                text="PAUSAR ⏸", bg="#e74c3c")

            self._animate()

    def stop_animation(self):
        self.animation_running = False

        if hasattr(self, 'play_pause_btn') and self.play_pause_btn.winfo_exists(): self.play_pause_btn.config(
            text="INICIAR ▶", bg="#2ecc71")
        if hasattr(self, 'zoom_play_btn') and self.zoom_play_btn.winfo_exists(): self.zoom_play_btn.config(
            text="INICIAR ▶", bg="#2ecc71")
        if hasattr(self, 'raw_zoom_play_btn') and self.raw_zoom_play_btn.winfo_exists(): self.raw_zoom_play_btn.config(
            text="INICIAR ▶", bg="#2ecc71")
        if hasattr(self,
                   'single_ch_play_btn') and self.single_ch_play_btn.winfo_exists(): self.single_ch_play_btn.config(
            text="INICIAR ▶", bg="#2ecc71")

        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    def _scrub_timeline(self, val):
        if self._is_updating_slider or self.data_matrix is None or self.is_ble_mode: return
        self.current_row = int(float(val))
        self._update_polar_graph()
        self._update_temporal_graph()
        self._force_update_zooms()
        if self.enable_hr_var.get():
            self._calculate_and_draw_hr()

    def _animate(self):
        if not self.animation_running: return

        # --- MODO 1: Adquisición desde el Stream BLE del ESP32 ---
        if self.is_ble_mode:
            new_chunks = []
            while not self.ble_queue.empty():
                new_chunks.append(self.ble_queue.get_nowait())

            if new_chunks:
                incoming_data = np.hstack(new_chunks)
                self.raw_data_matrix = np.hstack([self.raw_data_matrix, incoming_data])[:, -2000:]
                self.data_matrix = self.raw_data_matrix.copy()
                self._normalize_data()

                self.current_row = self.data_matrix.shape[1] - 1

            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()
            if self.enable_hr_var.get():
                now = time.time()
                if now - self.last_hr_calc_time >= self.hr_calc_interval:
                    self._calculate_and_draw_hr()
                    self.last_hr_calc_time = now

        # --- MODO 2: Reproducción convencional de Archivo Local / FHIR ---
        else:
            self._update_polar_graph()
            self._update_temporal_graph()
            self._force_update_zooms()
            if self.enable_hr_var.get():
                now = time.time()
                if now - self.last_hr_calc_time >= self.hr_calc_interval:
                    self._calculate_and_draw_hr()
                    self.last_hr_calc_time = now

            self.current_row += self.jump_scale.get()
            if self.current_row >= self.data_matrix.shape[1]:
                self.current_row = 0

        self._is_updating_slider = True
        self.timeline_scale.set(self.current_row)
        self._is_updating_slider = False

        self.after_id = self.root.after(self.refresh_scale.get(), self._animate)

    def _calculate_polar_points(self, radius, angles, values):
        pts = []
        for i in range(self.num_channels):
            r = radius * 0.5 * (1 + values[i] * 0.5)
            x = self.center_x - r * np.sin(angles[i])
            y = self.center_y - r * np.cos(angles[i])
            pts.extend([x, y])
        return pts

    def _update_polar_graph(self):
        if self.data_matrix is None or self.raw_data_matrix is None: return

        radius = 180
        angles = np.linspace(0, 2 * np.pi, self.num_channels, endpoint=False)
        total_samples = self.data_matrix.shape[1]
        trail_len = self.sample_width_scale.get()

        for i in range(1, trail_len + 1):
            past_idx = self.current_row - i
            if past_idx < 0: past_idx += total_samples

            values_past_norm = self.data_matrix[:, past_idx]
            pts_past = self._calculate_polar_points(radius, angles, values_past_norm)
            lines_id = self.polar_trail_ids[i - 1]
            age_ratio = (i - 1) / (trail_len - 1) if trail_len > 1 else 0

            for ch in range(self.num_channels):
                val_raw = self.raw_data_matrix[ch, past_idx]
                if val_raw >= 0:
                    r_col, g_col, b_col = int(150 * age_ratio), int(200 * age_ratio), 255
                else:
                    r_col, g_col, b_col = 255, int(255 * age_ratio), 0

                color = f'#{r_col:02x}{g_col:02x}{b_col:02x}'
                x1, y1 = pts_past[ch * 2], pts_past[ch * 2 + 1]
                next_ch = (ch + 1) % self.num_channels
                x2, y2 = pts_past[next_ch * 2], pts_past[next_ch * 2 + 1]

                if len(pts_past) >= 32:
                    self.canvas_polar.coords(lines_id[ch], x1, y1, x2, y2)
                    self.canvas_polar.itemconfig(lines_id[ch], fill=color, state='normal')
                else:
                    self.canvas_polar.itemconfig(lines_id[ch], state='hidden')

        for i in range(trail_len, self.max_trail_length):
            for line_id in self.polar_trail_ids[i]:
                self.canvas_polar.itemconfig(line_id, state='hidden')

        values_curr_norm = self.data_matrix[:, self.current_row]
        pts_curr = self._calculate_polar_points(radius, angles, values_curr_norm)

        if len(pts_curr) >= 32:
            for ch in range(self.num_channels):
                val_raw = self.raw_data_matrix[ch, self.current_row]
                color = '#0000FF' if val_raw >= 0 else '#FF0000'
                x1, y1 = pts_curr[ch * 2], pts_curr[ch * 2 + 1]
                next_ch = (ch + 1) % self.num_channels
                x2, y2 = pts_curr[next_ch * 2], pts_curr[next_ch * 2 + 1]

                self.canvas_polar.coords(self.polar_polygon_lines[ch], x1, y1, x2, y2)
                self.canvas_polar.itemconfig(self.polar_polygon_lines[ch], fill=color, state='normal')
                self.canvas_polar.tag_raise(self.polar_polygon_lines[ch])

    def _update_temporal_graph(self):
        if self.data_matrix is None or not self.temporal_line_ids: return

        win = self.temporal_window_scale.get()
        zoom = self.vertical_zoom_scale.get()

        start_idx = max(0, self.current_row - win // 2)
        end_idx = min(self.current_row + win // 2, self.data_matrix.shape[1])

        chunk = self.data_matrix[:, start_idx:end_idx]
        if chunk.size == 0: return

        spacing = self.temporal_height / self.num_channels
        x_scale = self.temporal_width / chunk.shape[1]

        for ch in range(self.num_channels):
            ch_y_center = (ch * spacing) + (spacing / 2)
            y_vals = ch_y_center - (chunk[ch, :] * zoom * (spacing * 0.4))
            x_vals = np.arange(len(y_vals)) * x_scale

            points = np.empty((x_vals.size + y_vals.size,), dtype=x_vals.dtype)
            points[0::2] = x_vals
            points[1::2] = y_vals

            self.canvas_temporal.coords(self.temporal_line_ids[ch], *points.tolist())

        sample_w = self.sample_width_scale.get()
        rel_pos = self.current_row - start_idx
        ax_start = max(0, (rel_pos - sample_w) * x_scale)
        ax_end = rel_pos * x_scale

        show_red_win = 'normal' if self.show_red_window_var.get() else 'hidden'
        self.canvas_temporal.coords(self.analysis_window_id, ax_start, 0, ax_end, self.temporal_height)
        self.canvas_temporal.itemconfig(self.analysis_window_id, state=show_red_win)

    def on_closing(self):
        self.stop_animation()
        if self.is_streaming_ble:
            self.stop_ble_stream()
        if self.ble_loop and self.ble_loop.is_running():
            try:
                if self.ble_client and self.ble_client.is_connected:
                    future = asyncio.run_coroutine_threadsafe(self._disconnect_ble_async(), self.ble_loop)
                    try:
                        future.result(timeout=1.0)
                    except Exception:
                        pass
                self.ble_loop.call_soon_threadsafe(self.ble_loop.stop)
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = DataVisualizer()
    app.run()