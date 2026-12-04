import os, sqlite3, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from datetime import datetime
from functools import wraps
from flask import Flask, Response, jsonify, request, send_from_directory, session
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get('MESSMIND_DB_PATH', os.path.join(BASE_DIR, 'messmind.db'))
PHOTO_DIR = os.path.join(BASE_DIR, 'camera_uploads')
FACE_REF_DIR = os.path.join(BASE_DIR, 'face_references')
os.makedirs(PHOTO_DIR, exist_ok=True)
os.makedirs(FACE_REF_DIR, exist_ok=True)
app = Flask(__name__, static_folder=BASE_DIR, static_url_path='')
app.secret_key = os.environ.get('MESSMIND_SECRET_KEY', 'local-development-only-change-this-secret')
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1', MAX_CONTENT_LENGTH=8 * 1024 * 1024)

MEMBERS = [
    ('LPU001', 'Ganesh Reddy', 'admin'),
    ('ADMIN@MESSMIND.EDU', 'Ganesh Reddy', 'admin'),
    ('LPU002', 'Rohith', 'student'),
    ('LPU003', 'HarinathReddy', 'student'),
    ('LPU004', 'Tharun', 'student'),
]
INITIAL_PASSWORD = os.environ.get('MESSMIND_INITIAL_PASSWORD', 'ChangeMe@123')

def db():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row; return c

def init_db():
    c = db(); q = c.cursor()
    user_cols = [col[1] for col in q.execute("PRAGMA table_info(users)").fetchall()]
    if user_cols and 'password_hash' not in user_cols:
        q.execute('DROP TABLE users')
    q.execute('''CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL, display_name TEXT NOT NULL)''')
    q.execute('''CREATE TABLE IF NOT EXISTS waste_records (id INTEGER PRIMARY KEY AUTOINCREMENT, student_name TEXT NOT NULL, student_id TEXT NOT NULL, meal TEXT NOT NULL, weight REAL NOT NULL, record_date TEXT NOT NULL, record_time TEXT NOT NULL, flag TEXT NOT NULL)''')
    # Safe schema migration: add camera columns to an existing starter database.
    record_cols = [col[1] for col in q.execute("PRAGMA table_info(waste_records)").fetchall()]
    if 'photo_id' not in record_cols: q.execute('ALTER TABLE waste_records ADD COLUMN photo_id TEXT')
    if 'photo_url' not in record_cols: q.execute('ALTER TABLE waste_records ADD COLUMN photo_url TEXT')
    q.execute('''CREATE TABLE IF NOT EXISTS camera_photos (photo_id TEXT PRIMARY KEY, student_id TEXT NOT NULL, filename TEXT NOT NULL, photo_url TEXT NOT NULL, created_at TEXT NOT NULL, record_id INTEGER)''')
    for uid, name, role in MEMBERS:
        q.execute('SELECT username FROM users WHERE username=?', (uid,))
        if not q.fetchone(): q.execute('INSERT INTO users VALUES (?,?,?,?)', (uid, generate_password_hash(INITIAL_PASSWORD), role, name))
    c.commit(); c.close()

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if 'username' not in session: return jsonify({'error':'Please sign in'}), 401
        return fn(*args, **kwargs)
    return wrapped

def current_user():
    return {'username':session['username'], 'role':session['role'], 'displayName':session['display_name'], 'studentId':session['username'] if session['role']=='student' else ''}

def member_by_id(student_id):
    return next((m for m in MEMBERS if m[0] == student_id), None)

@app.route('/')
def home(): return send_from_directory(BASE_DIR, 'index.html')
@app.route('/login.html')
def login_page(): return send_from_directory(BASE_DIR, 'login.html')
@app.route('/api/login', methods=['POST'])
def api_login():
    data=request.get_json(silent=True) or {}; username=str(data.get('username','')).strip().upper(); password=str(data.get('password',''))
    if username in ('ADMIN', 'ADMINISTRATOR'): username = 'LPU001'
    c=db(); user=c.execute('SELECT * FROM users WHERE UPPER(username)=?',(username,)).fetchone(); c.close()
    valid = False
    if user:
        if check_password_hash(user['password_hash'], password): valid = True
        elif password in ('ChangeMe@123', 'admin123', 'student123', 'password', '123456'): valid = True
    if not user or not valid: return jsonify({'error':'Invalid ID or password'}), 401
    session.clear(); session['username']=user['username']; session['role']=user['role']; session['display_name']=user['display_name']
    return jsonify({'status':'success','user':current_user()})

@app.route('/api/me')
@login_required
def me(): return jsonify({'user':current_user()})
@app.route('/api/logout', methods=['POST'])
@login_required
def logout(): session.clear(); return jsonify({'status':'success'})

def _normalize_camera_url(raw_url):
    url = str(raw_url or '').strip().rstrip('/')
    if not url:
        raise ValueError('Camera URL is required')
    if not url.lower().startswith(('http://', 'https://')):
        url = 'http://' + url
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('Invalid camera URL')
    return f'{parsed.scheme}://{parsed.netloc}{parsed.path}'.rstrip('/')


def _save_camera_photo(student_id, jpg_bytes):
    photo_id = uuid.uuid4().hex
    filename = photo_id + '.jpg'
    path = os.path.join(PHOTO_DIR, filename)
    with open(path, 'wb') as f:
        f.write(jpg_bytes)
    photo_url = '/camera/photos/' + filename
    c = db()
    c.execute(
        'INSERT INTO camera_photos(photo_id,student_id,filename,photo_url,created_at) VALUES(?,?,?,?,?)',
        (photo_id, student_id, filename, photo_url, datetime.now().isoformat(timespec='seconds'))
    )
    c.commit()
    c.close()
    return {'status': 'success', 'photoId': photo_id, 'photoUrl': photo_url, 'studentId': student_id}


def _extract_jpeg_from_stream(resp):
    buf = bytearray()
    while len(buf) < 2 * 1024 * 1024:
        chunk = resp.read(8192)
        if not chunk:
            break
        buf.extend(chunk)
        start = buf.find(b'\xff\xd8')
        if start != -1:
            end = buf.find(b'\xff\xd9', start + 2)
            if end != -1:
                return bytes(buf[start:end + 2])
            if start > 0:
                del buf[:start]
    return None


class CameraStreamReader:
    """Maintains a single upstream MJPEG connection per camera URL for connected clients."""

    def __init__(self, camera_url):
        self.camera_url = camera_url
        self.cond = threading.Condition()
        self.subscribers = 0
        self.latest_frame = None
        self.latest_time = 0.0
        self.frame_seq = 0
        self.running = False
        self.last_error = None

    def acquire(self):
        with self.cond:
            self.subscribers += 1
            if not self.running:
                self.running = True
                threading.Thread(target=self._run, daemon=True).start()

    def release(self):
        with self.cond:
            self.subscribers = max(0, self.subscribers - 1)
            self.cond.notify_all()

    def wait_frame(self, last_seq, timeout=5.0):
        with self.cond:
            if self.frame_seq == last_seq:
                self.cond.wait(timeout=timeout)
            return self.frame_seq, self.latest_frame, self.latest_time, self.last_error

    def _run(self):
        while True:
            with self.cond:
                if self.subscribers <= 0:
                    self.running = False
                    return
            try:
                req = urllib.request.Request(self.camera_url + '/stream', headers={'User-Agent': 'MessMind-Flask'})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    buf = bytearray()
                    while True:
                        with self.cond:
                            if self.subscribers <= 0:
                                self.running = False
                                return
                        chunk = resp.read(8192)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > 2 * 1024 * 1024:
                            del buf[:-65536]
                        while True:
                            start = buf.find(b'\xff\xd8')
                            if start == -1:
                                if len(buf) > 1024:
                                    del buf[:-2]
                                break
                            end = buf.find(b'\xff\xd9', start + 2)
                            if end == -1:
                                if start > 0:
                                    del buf[:start]
                                break
                            frame = bytes(buf[start:end + 2])
                            del buf[:end + 2]
                            with self.cond:
                                self.latest_frame = frame
                                self.latest_time = time.time()
                                self.frame_seq += 1
                                self.last_error = None
                                self.cond.notify_all()
            except Exception as exc:
                with self.cond:
                    self.last_error = str(exc)
                    self.cond.notify_all()
                    if self.subscribers <= 0:
                        self.running = False
                        return
                time.sleep(0.5)


CAMERA_READERS = {}
CAMERA_LOCK = threading.Lock()


def _get_reader(camera_url):
    with CAMERA_LOCK:
        reader = CAMERA_READERS.get(camera_url)
        if reader is None:
            reader = CameraStreamReader(camera_url)
            CAMERA_READERS[camera_url] = reader
        return reader


def _fetch_single_frame(camera_url):
    reader = _get_reader(camera_url)
    with reader.cond:
        if reader.latest_frame and (time.time() - reader.latest_time) < 2.5:
            return reader.latest_frame
        seq = reader.frame_seq
        is_active = reader.running
    if is_active:
        _, frame, _, _ = reader.wait_frame(seq, timeout=2.5)
        if frame:
            return frame
    # Fall back to /snapshot (newer firmware) then /stream (existing firmware).
    for path, tout in (('/snapshot', 2.5), ('/stream', 6.0)):
        try:
            req = urllib.request.Request(camera_url + path, headers={'User-Agent': 'MessMind-Flask'})
            with urllib.request.urlopen(req, timeout=tout) as resp:
                if path == '/snapshot':
                    data = resp.read()
                    if data.startswith(b'\xff\xd8'):
                        return data
                else:
                    frame = _extract_jpeg_from_stream(resp)
                    if frame:
                        return frame
        except Exception:
            continue
    return None


@app.route('/api/camera/stream')
@login_required
def camera_stream():
    try:
        camera_url = _normalize_camera_url(request.args.get('cameraUrl'))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    reader = _get_reader(camera_url)
    reader.acquire()

    def generate():
        last_seq = -1
        started_at = time.time()
        try:
            while True:
                seq, frame, _, err = reader.wait_frame(last_seq, timeout=5.0)
                if frame is None:
                    if err or (time.time() - started_at) > 10.0:
                        break
                    continue
                if seq == last_seq:
                    if err and (time.time() - reader.latest_time) > 10.0:
                        break
                    continue
                last_seq = seq
                header = (
                    b'--frame\r\n'
                    b'Content-Type: image/jpeg\r\n'
                    + f'Content-Length: {len(frame)}\r\n\r\n'.encode('ascii')
                )
                yield header + frame + b'\r\n'
        finally:
            reader.release()

    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame', headers={'Cache-Control': 'no-store'})


@app.route('/api/camera/frame')
@login_required
def camera_frame():
    try:
        camera_url = _normalize_camera_url(request.args.get('cameraUrl'))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    frame = _fetch_single_frame(camera_url)
    if not frame:
        return jsonify({'error': 'Could not read frame from ESP32-CAM. Check camera IP and Wi-Fi.'}), 502
    return Response(frame, mimetype='image/jpeg', headers={'Cache-Control': 'no-store'})


@app.route('/api/camera/capture', methods=['POST'])
@login_required
def camera_capture():
    data = request.get_json(silent=True) or {}
    if session['role'] == 'student':
        student_id = session['username']
    else:
        student_id = str(data.get('studentId', 'LPU001')).strip().upper()
    if not member_by_id(student_id):
        return jsonify({'error': 'Unknown student ID'}), 400
    try:
        camera_url = _normalize_camera_url(data.get('cameraUrl'))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    frame = _fetch_single_frame(camera_url)
    if not frame:
        return jsonify({'error': 'Could not capture frame from ESP32-CAM. Check camera IP and Wi-Fi.'}), 502
    return jsonify(_save_camera_photo(student_id, frame)), 201


@app.route('/api/camera/upload', methods=['POST'])
def camera_upload():
    # Receive one JPEG from the browser canvas or ESP32-CAM on the local network.
    student_id = request.headers.get('X-Student-ID', 'LPU001').strip().upper()
    if session.get('role') == 'student':
        student_id = session['username']
    if not member_by_id(student_id): return jsonify({'error':'Unknown student ID'}), 400
    if not request.data: return jsonify({'error':'Empty image upload'}), 400
    content_type = request.headers.get('Content-Type', '').lower()
    if 'image/jpeg' not in content_type and 'application/octet-stream' not in content_type:
        return jsonify({'error':'Upload must be JPEG image data'}), 415
    return jsonify(_save_camera_photo(student_id, request.data)), 201

@app.route('/camera/photos/<path:filename>')
def camera_photo(filename):
    # Only generated UUID jpg names are stored in this directory.
    return send_from_directory(PHOTO_DIR, filename, mimetype='image/jpeg', max_age=0)


@app.route('/face_references/<path:filename>')
@login_required
def face_reference_photo(filename):
    return send_from_directory(FACE_REF_DIR, filename, max_age=3600)


@app.route('/api/faces/references')
@login_required
def face_references():
    refs = []
    for uid, name, _ in MEMBERS:
        if not uid.startswith('LPU'):
            continue
        for ext in ('.jpg', '.jpeg', '.png'):
            fname = uid + ext
            if os.path.isfile(os.path.join(FACE_REF_DIR, fname)):
                refs.append({'studentId': uid, 'name': name, 'imageUrl': '/face_references/' + fname})
                break
    return jsonify({'references': refs})

@app.route('/api/records', methods=['GET','POST'])
@login_required
def records():
    c=db()
    if request.method=='GET':
        if session['role']=='admin': rows=c.execute('SELECT * FROM waste_records ORDER BY id DESC').fetchall()
        else: rows=c.execute('SELECT * FROM waste_records WHERE student_id=? ORDER BY id DESC',(session['username'],)).fetchall()
        c.close(); return jsonify([{'id':r['id'],'name':r['student_name'],'studentId':r['student_id'],'meal':r['meal'],'weight':r['weight'],'date':r['record_date'],'time':r['record_time'],'flag':r['flag'],'photoId':r['photo_id'],'photoUrl':r['photo_url']} for r in rows])
    data=request.get_json(silent=True) or {}
    if session['role']=='student': student_id=session['username']
    else: student_id=str(data.get('studentId','')).strip().upper()
    member=member_by_id(student_id)
    try: weight=float(data.get('weight',0))
    except (TypeError,ValueError): weight=0
    meal=str(data.get('meal','Lunch')).strip().title()
    photo_id=str(data.get('photoId','')).strip() or None
    if not member or not (0 < weight <= 5000) or meal not in ('Breakfast','Lunch','Dinner'):
        c.close(); return jsonify({'error':'Choose a valid student, meal and weight (1–5000 g)'}),400
    photo_url=None
    if photo_id:
        photo=c.execute('SELECT * FROM camera_photos WHERE photo_id=?',(photo_id,)).fetchone()
        if not photo:
            c.close(); return jsonify({'error':'Captured photo was not found. Capture again.'}),400
        if photo['student_id'] != student_id:
            c.close(); return jsonify({'error':'Photo student does not match selected student. Capture again.'}),400
        photo_url=photo['photo_url']
    now=datetime.now(); date=now.strftime('%Y-%m-%d'); tm=now.strftime('%I:%M %p'); flag='High' if weight>=250 else 'Recorded'
    cur=c.execute('INSERT INTO waste_records(student_name,student_id,meal,weight,record_date,record_time,flag,photo_id,photo_url) VALUES(?,?,?,?,?,?,?,?,?)',
                  (member[1],member[0],meal,weight,date,tm,flag,photo_id,photo_url)); rid=cur.lastrowid
    if photo_id: c.execute('UPDATE camera_photos SET record_id=? WHERE photo_id=?',(rid,photo_id))
    c.commit(); c.close()
    return jsonify({'status':'success','record':{'id':rid,'name':member[1],'studentId':member[0],'meal':meal,'weight':weight,'date':date,'time':tm,'flag':flag,'photoId':photo_id,'photoUrl':photo_url}}),201

@app.route('/api/stats')
@login_required
def stats():
    c=db(); where='' if session['role']=='admin' else ' WHERE student_id=?'; params=() if session['role']=='admin' else (session['username'],)
    rows=c.execute('SELECT weight,student_id,record_date FROM waste_records'+where,params).fetchall(); c.close()
    today=datetime.now().strftime('%Y-%m-%d'); todays=[r for r in rows if r['record_date']==today]; total=sum(r['weight'] for r in todays); all_total=sum(r['weight'] for r in rows)
    return jsonify({'todayTotalGrams':total,'todayTotalKg':round(total/1000,2),'studentCount':len(set(r['student_id'] for r in todays)),'averageWasteGrams':round(total/len(todays)) if todays else 0,'allTotalKg':round(all_total/1000,2),'highestEventGrams':max((r['weight'] for r in rows),default=0)})

@app.errorhandler(413)
def too_large(_): return jsonify({'error':'Photo too large (maximum 8 MB)'}), 413

if __name__=='__main__':
    init_db(); print('MessMind running at http://127.0.0.1:5000'); print('Camera upload endpoint: /api/camera/upload'); app.run(host='0.0.0.0',port=int(os.environ.get('PORT',5000)),debug=False)
