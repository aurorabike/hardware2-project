# Heart Rate & HRV Measurement (Hardware 2 Project)

**Developed by Group-2 (Angry Birds)**
*Metropolia University of Applied Sciences*

A simple and affordable **Raspberry Pi Pico W** device built with MicroPython to measure real-time heart rate, display live pulse waveforms on an OLED screen, calculate Heart Rate Variability (HRV) locally, and connect to **Kubios Cloud** for stress and recovery analysis.

---

## Why This Project?

High stress affects most people physically and mentally, yet standard heart rate monitors rarely show live pulse waveforms or detailed HRV data, and medical-grade devices are expensive. This project solves that by offering an easy-to-use, low-cost device with a clear display and cloud HRV analysis.

---

## Features

- **Measure HR:** Shows live BPM and a scrolling pulse waveform on the OLED screen, with 3 LEDs blinking in sync with each heartbeat.
- **Basic HRV Analysis:** Calculates **Mean HR**, **Mean PPI**, **RMSSD**, and **SDNN** directly on the Pico W.
- **Kubios Cloud:** Sends pulse intervals over Wi-Fi/MQTT to Kubios Cloud and displays **SNS (Stress)** and **PNS (Recovery)** indexes.
- **History:** Saves recorded pulse waveforms (`history.txt`) and past results for later viewing.

---

## Hardware & Pinout

All pins are defined in `config.py`:

| Component | Pico W Pin |
| **Pulse Sensor (Crowtail v2.0)** | `GP26` (ADC0) |
| **OLED Display (SSD1306 128×64)** | `GP14` (SDA), `GP15` (SCL) |
| **Rotary Encoder (A / B / Switch)** | `GP10`, `GP11`, `GP12` |
| **Push Buttons (`SW0`, `SW1`, `SW2`)** | `GP9`, `GP8`, `GP7` |
| **Heartbeat LEDs** | `GP22`, `GP21`, `GP20` |

---

## Project Files

- `main.py` — Starts the app, shows the team logo, and opens the main menu.
- `menu.py` — Handles rotary encoder navigation, live measurement, and history playback.
- `display.py` — Controls the OLED screen, slide animations, waveforms, and result views.
- `processing.py` — Filters the pulse signal and calculates BPM, PPI, SDNN, and RMSSD.
- `hardware.py` & `sampling.py` — Reads sensor data at 250 Hz and handles button/encoder interrupts.
- `storage.py` — Manages Wi-Fi/MQTT connection and saved results.
- `config.py` — Stores all pin numbers, Wi-Fi settings, and layout constants.
- `binary.py` — Contains icons, fonts, and the startup bitmap logo.
- `lib/` — Required MicroPython drivers (`ssd1306`, `piotimer`, `fifo`, `filefifo`).

---

## Install & Run:

1. **Set Wi-Fi & MQTT:**
2. **Connect the Raspberry Pi Pico W:**
3. **Use the Device:**

---

## Contact:

Group-2 (Angry Birds): School of ICT; Metropolia University of Appled Sciences

- `Email` :
   Johan Slotte       :`johan.slotte@metropolia.fi`
   Yanjun Kang        :`yanjun.kang@metropolia.fi`
   Mahmudul Hasan Sany:`mahmudul.sany@metropolia.fi`