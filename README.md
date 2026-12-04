# MessMind — ESP32-CAM + live HX711 integration

This project folder keeps the original MessMind dashboard/login and adds:
- ESP32-CAM MJPEG live preview (`/stream`)
- Capture from the website; the ESP32-CAM uploads a JPEG to Flask
- Flask saves photos in `camera_uploads/` and returns a photo ID
- Save waste record with that photo ID; the photo URL is stored with the record
- Arduino Web Serial live HX711 readings (9600 baud, `MM_WEIGHT:<grams>` lines)

## 1. Run the website (Windows)
1. Extract this ZIP completely.
2. Open Command Prompt in the `ece-project-main` folder (the folder containing `app.py`).
3. Run:
   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python app.py
   ```
4. On the laptop, open `http://127.0.0.1:5000`.
5. Initial accounts use the temporary password `ChangeMe@123` (unless you set `MESSMIND_INITIAL_PASSWORD` before first run). IDs: LPU001 admin, LPU002 Rohith, LPU003 HarinathReddy, LPU004 Tharun.

The original ZIP's backend uses SQLite (`messmind.db`), not Firebase. Camera/photo integration is added to that same SQLite backend; it does not silently switch or configure Firebase.

## 2. Configure and upload the ESP32-CAM sketch
1. Open `ESP32_CAM_MessMind.ino` in Arduino IDE.
2. Replace `YOUR_WIFI_NAME` and `YOUR_WIFI_PASSWORD` with the same Wi-Fi credentials used by the laptop. Do not publish the sketch with your password in it.
3. On the laptop, run `ipconfig` and find the Wi-Fi adapter's IPv4 address (for example, `192.168.x.x`). Replace `YOUR_LAPTOP_LAN_IP` in `MESSMIND_UPLOAD_URL` with that laptop IPv4 address. Keep `:5000/api/camera/upload` at the end. Do **not** use `127.0.0.1` or `localhost` in the ESP32 URL.
4. Arduino IDE board: **AI Thinker ESP32-CAM**. Select the correct COM port and upload the sketch using your usual working upload wiring.
5. Open Serial Monitor at **115200 baud**. After Wi-Fi connects, note the `Camera IP address` shown there.

## 3. Connect live preview and capture
1. Keep Flask running and keep the laptop and ESP32-CAM on the same Wi-Fi/LAN.
2. Sign in to MessMind, open **Capture & log**.
3. In **ESP32-CAM address**, enter `http://` followed by the camera IP from Serial Monitor (example: `http://192.168.1.45`). Do not add `/stream`.
4. Click **Connect camera**. The live preview should appear.
5. Select the student and click **Capture photo**. The image is uploaded to Flask and the website displays the captured photo.
6. Check the weight (it is filled from the Arduino's live serial reading when connected), choose the meal, then click **Save waste record**. The photo is linked to that record and appears in the Photo column.

## 4. Arduino live weight
- Connect Arduino by USB and click **Connect Arduino** in the dashboard.
- Chrome/Edge desktop supports Web Serial; choose the Arduino COM port.
- Arduino must print one line per reading at 9600 baud, for example `MM_WEIGHT:125.50`.
- The active capture form's waste-weight field updates from the live reading. Check the value before saving.

## Notes / troubleshooting
- If camera IP changes after reboot, update the address field on the website and click Connect camera again.
- If preview does not load, open `http://CAMERA_IP/` directly in the browser to confirm the ESP32 camera server is running.
- If capture says upload failed, check that Flask is running, the ESP32 sketch's laptop IP is correct, and Windows Firewall allows Python on your private network.
- Captured files are stored under `camera_uploads/`; photo metadata and record association are in `messmind.db`. Back up both.
- Camera capture is **not face recognition**. Confirm student identity manually and obtain consent before capturing/storing student photos. This is a local-network prototype; do not expose the Flask development server directly to the public internet.
- The uploaded sketch's Wi-Fi and laptop IP values have been replaced with placeholders. Fill them before uploading.
