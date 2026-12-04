
#include "esp_camera.h"
#include "img_converters.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClient.h>
#include "esp_http_server.h"
#include <string.h>

// =====================================
// MESSMIND ESP32-CAM
// RGB565 SENSOR + SOFTWARE JPEG
// =====================================

// Enter your existing WiFi details
const char* ssid = "GANESH()";
const char* password = "gggggggg";

// Flask server on your laptop
// Update this IP if your laptop's IP changes
const char* MESSMIND_UPLOAD_URL =
  "http://YOUR_LAPTOP_LAN_IP:5000/api/camera/upload";

// AI THINKER ESP32-CAM PINS
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5

#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

httpd_handle_t camera_httpd = NULL;

// =====================================
// CONVERT FRAME TO JPEG
// =====================================

bool getJPEG(camera_fb_t *fb, uint8_t **jpg, size_t *jpg_len) {

  if (!fb) return false;

  if (fb->format == PIXFORMAT_JPEG) {
    *jpg = NULL;
    *jpg_len = 0;
    return false;
  }

  return frame2jpg(fb, 80, jpg, jpg_len);
}

// =====================================
// HOME PAGE
// =====================================

static esp_err_t index_handler(httpd_req_t *req) {

  const char html[] =
    "<!DOCTYPE html><html><head>"
    "<title>MessMind Camera</title>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "</head>"

    "<body style='text-align:center;font-family:Arial;"
    "background:#111;color:white;padding:15px'>"

    "<h2>MessMind - Student Camera</h2>"
    "<p>Smart Hostel Food Waste Monitoring</p>"

    "<img src='/stream' "
    "style='width:100%;max-width:640px;border-radius:10px'>"

    "<br><br>"

    "<label>Student ID:</label><br>"
    "<input id='studentId' value='LPU001' "
    "style='padding:10px;margin:8px;width:200px'>"

    "<br>"

    "<label>Food Waste Record ID (optional):</label><br>"
    "<input id='recordId' placeholder='Enter record ID' "
    "style='padding:10px;margin:8px;width:200px'>"

    "<br><br>"

    "<button onclick='capturePhoto()' "
    "style='padding:14px 24px;background:#e53935;color:white;"
    "border:0;border-radius:8px;font-size:16px'>"

    "Capture & Save to MessMind"

    "</button>"

    "<p id='status'>Ready to capture</p>"

    "<script>"
    "async function capturePhoto(){"

    "let student=document.getElementById('studentId').value.trim();"
    "let record=document.getElementById('recordId').value.trim();"
    "let status=document.getElementById('status');"

    "if(!student){"
    "status.innerText='Please enter Student ID';"
    "return;"
    "}"

    "status.innerText='Capturing and uploading photo...';"

    "let url='/capture?studentId='+encodeURIComponent(student);"

    "if(record){"
    "url+='&recordId='+encodeURIComponent(record);"
    "}"

    "try{"

    "let response=await fetch(url);"
    "let result=await response.text();"

    "if(response.ok){"
    "status.innerText=result;"
    "}else{"
    "status.innerText='Upload failed: '+result;"
    "}"

    "}catch(error){"
    "status.innerText='Camera connection error';"
    "}"

    "}"
    "</script>"

    "</body></html>";

  httpd_resp_set_type(req, "text/html");

  return httpd_resp_send(
    req, html, HTTPD_RESP_USE_STRLEN
  );
}

// =====================================
// PHOTO CAPTURE + UPLOAD TO MESSMIND
// =====================================

static esp_err_t capture_handler(httpd_req_t *req) {

  // Allow the MessMind page on the laptop to call this camera endpoint.
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Methods", "GET, OPTIONS");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Headers", "Content-Type");

  // Capture camera frame
  camera_fb_t *fb = esp_camera_fb_get();

  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }

  // Convert RGB565 frame to JPEG
  uint8_t *jpg = NULL;
  size_t jpg_len = 0;

  bool converted = getJPEG(fb, &jpg, &jpg_len);

  esp_camera_fb_return(fb);

  if (!converted || !jpg) {
    if (jpg) free(jpg);

    httpd_resp_send_500(req);
    return ESP_FAIL;
  }

  // =====================================
  // GET STUDENT ID AND RECORD ID
  // =====================================

  char query[128] = {0};
  char student_id[32] = {0};
  char record_id[32] = {0};

  if (httpd_req_get_url_query_str(
        req, query, sizeof(query)) == ESP_OK) {

    httpd_query_key_value(
      query,
      "studentId",
      student_id,
      sizeof(student_id)
    );

    httpd_query_key_value(
      query,
      "recordId",
      record_id,
      sizeof(record_id)
    );
  }

  // Default student ID if none entered
  if (strlen(student_id) == 0) {
    strcpy(student_id, "LPU001");
  }

  Serial.println();
  Serial.println("MessMind photo capture");
  Serial.print("Student ID: ");
  Serial.println(student_id);

  // =====================================
  // UPLOAD JPEG TO FLASK WEBSITE
  // =====================================

  if (WiFi.status() != WL_CONNECTED) {

    free(jpg);

    httpd_resp_set_status(
      req, "503 Service Unavailable"
    );

    return httpd_resp_sendstr(
      req, "WiFi disconnected"
    );
  }

  WiFiClient client;
  HTTPClient http;

  http.setTimeout(15000);

  if (!http.begin(client, MESSMIND_UPLOAD_URL)) {

    free(jpg);

    httpd_resp_send_500(req);

    return ESP_FAIL;
  }

  http.addHeader("Content-Type", "image/jpeg");

  http.addHeader(
    "X-Student-ID",
    student_id
  );

  if (strlen(record_id) > 0) {

    http.addHeader(
      "X-Record-ID",
      record_id
    );
  }

  Serial.println("Uploading photo to MessMind...");

  int upload_status = http.POST(jpg, jpg_len);
  String upload_body = http.getString();
  Serial.print("Upload HTTP status: "); Serial.println(upload_status);
  Serial.println(upload_body);
  http.end();
  free(jpg);

  // Relay Flask's JSON {photoId, photoUrl, studentId} to the website.
  httpd_resp_set_type(req, "application/json");
  if (upload_status == 201) {
    Serial.println("Photo saved to MessMind!");
    return httpd_resp_sendstr(req, upload_body.c_str());
  }
  httpd_resp_set_status(req, "500 Internal Server Error");
  if (upload_body.length() == 0) upload_body = "{\"error\":\"Photo upload failed. Check Flask server and laptop IP.\"}";
  return httpd_resp_sendstr(req, upload_body.c_str());
}

// =====================================
// LIVE VIDEO STREAM
// =====================================

static esp_err_t stream_handler(httpd_req_t *req) {

  esp_err_t result = ESP_OK;

  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_type(
    req,
    "multipart/x-mixed-replace;boundary=frame"
  );

  while (true) {

    camera_fb_t *fb = esp_camera_fb_get();

    if (!fb) {
      result = ESP_FAIL;
      break;
    }

    uint8_t *jpg = NULL;
    size_t jpg_len = 0;

    bool converted = getJPEG(
      fb,
      &jpg,
      &jpg_len
    );

    esp_camera_fb_return(fb);

    if (!converted || !jpg) {

      if (jpg) free(jpg);

      result = ESP_FAIL;
      break;
    }

    char header[128];

    result = httpd_resp_send_chunk(
      req,
      "\r\n--frame\r\n",
      12
    );

    if (result == ESP_OK) {

      snprintf(
        header,
        sizeof(header),
        "Content-Type: image/jpeg\r\n"
        "Content-Length: %u\r\n\r\n",
        (unsigned int)jpg_len
      );

      result = httpd_resp_send_chunk(
        req,
        header,
        strlen(header)
      );
    }

    if (result == ESP_OK) {

      result = httpd_resp_send_chunk(
        req,
        (const char *)jpg,
        jpg_len
      );
    }

    free(jpg);

    if (result != ESP_OK) {
      break;
    }

    delay(30);
  }

  return result;
}

static esp_err_t snapshot_handler(httpd_req_t *req) {
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  uint8_t *jpg = NULL;
  size_t jpg_len = 0;
  bool converted = getJPEG(fb, &jpg, &jpg_len);
  esp_camera_fb_return(fb);
  if (!converted || !jpg) {
    if (jpg) free(jpg);
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char *)jpg, jpg_len);
  free(jpg);
  return res;
}

static esp_err_t capture_options_handler(httpd_req_t *req) {
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Methods", "GET, OPTIONS");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Headers", "Content-Type");
  return httpd_resp_send(req, NULL, 0);
}

// =====================================
// START CAMERA WEB SERVER
// =====================================

void startCameraServer() {

  httpd_config_t config =
    HTTPD_DEFAULT_CONFIG();

  httpd_uri_t index_uri = {
    .uri = "/",
    .method = HTTP_GET,
    .handler = index_handler,
    .user_ctx = NULL
  };

  httpd_uri_t capture_uri = {
    .uri = "/capture",
    .method = HTTP_GET,
    .handler = capture_handler,
    .user_ctx = NULL
  };

  httpd_uri_t snapshot_uri = {
    .uri = "/snapshot",
    .method = HTTP_GET,
    .handler = snapshot_handler,
    .user_ctx = NULL
  };

  httpd_uri_t capture_options_uri = {
    .uri = "/capture",
    .method = HTTP_OPTIONS,
    .handler = capture_options_handler,
    .user_ctx = NULL
  };

  httpd_uri_t stream_uri = {
    .uri = "/stream",
    .method = HTTP_GET,
    .handler = stream_handler,
    .user_ctx = NULL
  };

  if (httpd_start(
        &camera_httpd,
        &config
      ) == ESP_OK) {

    httpd_register_uri_handler(
      camera_httpd,
      &index_uri
    );

    httpd_register_uri_handler(
      camera_httpd,
      &capture_uri
    );

    httpd_register_uri_handler(
      camera_httpd,
      &snapshot_uri
    );

    httpd_register_uri_handler(
      camera_httpd,
      &capture_options_uri
    );

    httpd_register_uri_handler(
      camera_httpd,
      &stream_uri
    );

    Serial.println(
      "MessMind camera server started"
    );

  } else {

    Serial.println(
      "Web server failed to start"
    );
  }
}

// =====================================
// SETUP
// =====================================

void setup() {

  Serial.begin(115200);
  delay(1500);

  Serial.println();
  Serial.println("==============================");
  Serial.println(" MESSMIND ESP32-CAM STARTING");
  Serial.println("==============================");

  camera_config_t config = {};

  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;

  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;

  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;

  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;

  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;

  config.xclk_freq_hz = 20000000;

  // Sensor does not support hardware JPEG
  config.pixel_format = PIXFORMAT_RGB565;

  // Low resolution for RGB565
  config.frame_size = FRAMESIZE_QVGA;
  config.jpeg_quality = 12;
  config.fb_count = 1;

  if (psramFound()) {
    Serial.println("PSRAM detected");
  } else {
    Serial.println("PSRAM not detected");
  }

  // Initialize camera
  Serial.println("Initializing camera...");

  esp_err_t err = esp_camera_init(&config);

  if (err != ESP_OK) {

    Serial.printf(
      "Camera initialization failed: 0x%x\n",
      err
    );

    Serial.println(
      "Check sensor and camera connection"
    );

    return;
  }

  Serial.println(
    "MessMind camera initialized successfully!"
  );

  // Connect WiFi
  Serial.println("Connecting to WiFi...");

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);

  WiFi.begin(
    ssid,
    password
  );

  int attempts = 0;

  while (
    WiFi.status() != WL_CONNECTED &&
    attempts < 40
  ) {

    delay(500);
    Serial.print(".");
    attempts++;
  }

  if (WiFi.status() != WL_CONNECTED) {

    Serial.println(
      "\nWiFi connection failed!"
    );

    return;
  }

  Serial.println("\nWiFi connected!");

  Serial.print("Camera IP address: ");
  Serial.println(WiFi.localIP());

  startCameraServer();

  Serial.println("==============================");
  Serial.println(" MESSMIND CAMERA READY!");
  Serial.println("==============================");
}

// =====================================
// LOOP
// =====================================

void loop() {
  delay(1000);
}
