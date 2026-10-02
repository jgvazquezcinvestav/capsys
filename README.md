# Multichannel Visualizer PRO / Visualizador Multicanal PRO (Capsys)

Herramienta biomédica de escritorio desarrollada en Python para la adquisición en tiempo real, visualización, procesamiento digital de señales (DSP) e integración en la nube de señales multicanal (16 canales).

Este proyecto incluye **dos versiones idénticas en funcionalidad**, diferenciadas por el idioma de su interfaz gráfica:
- 🇪🇸 **Español:** [`visualizerprofihr3.py`](visualizerprofihr3.py)
- 🇬🇧 **English:** [`visualizer3eng.py`](visualizer3eng.py)

---

## 🚀 Para Revisores: Descarga Rápida de Ejecutables (.exe)

Si eres revisor y **no deseas instalar Python ni configurar entornos**, descarga el ejecutable listo para Windows en tu idioma preferido:

| Idioma / Language | Archivo Ejecutable (.exe) | Código Fuente |
| :--- | :--- | :--- |
| 🇪🇸 **Español** | 📦 **[Descargar visualizerprofihr3.exe](https://github.com/jgvazquezcinvestav/capsys/releases/download/v2.0.0/visualizerprofihr3.exe)** | [`visualizerprofihr3.py`](visualizerprofihr3.py) |
| 🇬🇧 **English** | 📦 **[Download visualizer3eng.exe](https://github.com/jgvazquezcinvestav/capsys/releases/download/v2.0.0/visualizer3eng.exe)** | [`visualizer3eng.py`](visualizer3eng.py) |

🏷️ **[Ver todas las versiones en GitHub Releases](https://github.com/jgvazquezcinvestav/capsys/releases/tag/v2.0.0)**

> [!NOTE]
> Al tratarse de un repositorio privado, debes haber iniciado sesión en tu cuenta de GitHub con permisos de revisor o colaborador asignados.
> Al ejecutar por primera vez en Windows, si aparece la advertencia de *SmartScreen*, selecciona **Más información** > **Ejecutar de todas formas**.

---

## 🌟 Funcionalidades Principales

1. **Visualización Multicanal (16 Canales):**
   - Gráfica temporal continua con asignación individual de colores para cada derivación.
   - Gráfica polar en tiempo real para análisis vectorial de fases y dispersión angular.

2. **Adquisición Inalámbrica BLE (Bluetooth Low Energy):**
   - Recepción continua de paquetes de datos transmitidos por microcontroladores ESP32 vía GATT (`bleak`).
   - Modo de buffer circular para evitar pérdida de muestras durante la animación.

3. **Integración Bidireccional FHIR Cloud (Google Healthcare API):**
   - Subida y consulta directa de estudios cardiológicos asociados a pacientes mediante recursos estándar FHIR (`Patient` y `Observation`).
   *Nota: La lectura de archivos locales y la captura BLE funcionan de forma 100% independiente sin requerir credenciales de Google.*

4. **Procesamiento Digital de Señal (DSP):**
   - Filtro paso de banda digital Butterworth (0.5 Hz - 40 Hz) para remoción de deriva de línea base y ruido de alta frecuencia.
   - Cálculo y visualización de Frecuencia Cardíaca (HR / BPM) mediante detección de picos en ventana móvil.

5. **Herramientas de Inspección y Zoom:**
   - **SuperZoom:** Ventana ampliada dedicada a la inspección de un canal individual con escala en mV y tiempo.
   - **Zoom Normalizado y Absoluto:** Modos automáticos y calibrados a 0.5 mV.

---

## 📋 Requisitos para Ejecución desde Código Fuente

- **Sistema Operativo:** Windows 10 / 11
- **Python:** 3.10 o superior (compatible con Python 3.14)

### Instalación de Dependencias

```bash
# 1. Clonar el repositorio
git clone https://github.com/jgvazquezcinvestav/capsys.git
cd capsys

# 2. Crear y activar entorno virtual
python -m venv .venv
.\.venv\Scripts\activate

# 3. Instalar librerías requeridas
pip install -r requirements.txt
```

### Ejecutar la Aplicación

- **Versión en Español:**
  ```bash
  python visualizerprofihr3.py
  ```

- **English Version:**
  ```bash
  python visualizer3eng.py
  ```

---

## 📦 Compilación con PyInstaller (Opcional)

Si deseas compilar nuevamente los binarios en tu máquina:

```bash
# Compilar versión en Español:
pyinstaller visualizerprofihr3.spec

# Compilar versión en Inglés:
pyinstaller visualizer3eng.spec
```
Los ejecutables resultantes se generarán en la carpeta `dist/`.
