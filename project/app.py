from flask import Flask, render_template, request, redirect, session, url_for, flash, jsonify
import pymysql.cursors
import hashlib

app = Flask(__name__)
app.secret_key = "super_secret_change_this"

db_config = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "voting_system",
    "cursorclass": pymysql.cursors.DictCursor
}


def get_db_conn():
    return pymysql.connect(**db_config)

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def ensure_default_admin():
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE role='admin' LIMIT 1;")
            admin = cur.fetchone()
            if not admin:
                hashed = hash_password("admin123")
                cur.execute("INSERT INTO users (username, password, role) VALUES (%s, %s, 'admin');", ("admin", hashed))
                conn.commit()
                print("Default admin created: admin / admin123")
    finally:
        conn.close()

ensure_default_admin()



@app.route('/')
def index():
    if 'user_id' in session:
        if session.get('role') == 'admin':
            return redirect('/admin')
        else:
            return redirect('/dashboard')
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        if not username or not password:
            flash("Fill all fields", "danger")
            return redirect('/register')
        conn = get_db_conn()
        try:
            with conn.cursor() as cur:
                hashed = hash_password(password)
                try:
                    cur.execute("INSERT INTO users (username, password, role) VALUES (%s, %s, 'voter');", (username, hashed))
                    conn.commit()
                    flash("Registered! Please login.", "success")
                    return redirect('/')
                except pymysql.err.IntegrityError:
                    flash("Username already exists", "danger")
                    return redirect('/register')
        finally:
            conn.close()
    return render_template('register.html')


@app.route('/login', methods=['POST'])
def login():
    username = request.form['username'].strip()
    password = request.form['password']
    hashed = hash_password(password)
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE username=%s AND password=%s LIMIT 1;", (username, hashed))
            user = cur.fetchone()
            if not user:
                flash("Invalid credentials", "danger")
                return redirect('/')
          
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            session['has_voted'] = bool(user['has_voted'])
            if user['role'] == 'admin':
                return redirect('/admin')
            return redirect('/dashboard')
    finally:
        conn.close()


@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')


@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session or session.get('role') != 'voter':
        return redirect('/')
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            
            cur.execute("SELECT election_active FROM settings WHERE id=1;")
            setting = cur.fetchone()
            active = bool(setting['election_active']) if setting else False

            cur.execute("SELECT * FROM candidates ORDER BY position, votes DESC;")
            candidates = cur.fetchall()
            return render_template('user_dashboard.html', candidates=candidates, active=active, has_voted=session.get('has_voted', False))
    finally:
        conn.close()


@app.route('/vote/<int:candidate_id>', methods=['POST'])
def vote(candidate_id):
    if 'user_id' not in session or session.get('role') != 'voter':
        return jsonify({"success": False, "message": "Login required"}), 401

    voter_id = session['user_id']

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT election_active FROM settings WHERE id=1;")
            s = cur.fetchone()
            if not s or not s['election_active']:
                return jsonify({"success": False, "message": "Election is not active."}), 400

           
            cur.execute("SELECT has_voted FROM users WHERE id=%s;", (voter_id,))
            u = cur.fetchone()
            if u and u['has_voted']:
                return jsonify({"success": False, "message": "Already voted."}), 400

            
            cur.execute("UPDATE candidates SET votes = votes + 1 WHERE id=%s;", (candidate_id,))
            cur.execute("UPDATE users SET has_voted = TRUE WHERE id=%s;", (voter_id,))
            cur.execute("INSERT INTO votes (voter_id, candidate_id) VALUES (%s, %s);", (voter_id, candidate_id))
            conn.commit()
            session['has_voted'] = True
            return jsonify({"success": True, "message": "Vote recorded."})
    finally:
        conn.close()

@app.route('/admin')
def admin_dashboard():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect('/')
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM candidates ORDER BY position, votes DESC;")
            candidates = cur.fetchall()
            cur.execute("SELECT id, username, role, has_voted, created_at FROM users ORDER BY created_at DESC;")
            users = cur.fetchall()
            cur.execute("SELECT election_active FROM settings WHERE id=1;")
            s = cur.fetchone()
            active = bool(s['election_active']) if s else False
            return render_template('admin_dashboard.html', candidates=candidates, users=users, active=active)
    finally:
        conn.close()


@app.route('/admin/add_candidate', methods=['POST'])
def add_candidate():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect('/')
    name = request.form['name'].strip()
    position = request.form.get('position', 'General').strip()
    if not name:
        flash("Candidate name cannot be empty", "danger")
        return redirect('/admin')

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO candidates (name, position) VALUES (%s, %s);", (name, position))
            conn.commit()
            flash("Candidate added", "success")
            return redirect('/admin')
    finally:
        conn.close()


@app.route('/admin/delete_candidate/<int:candidate_id>', methods=['POST'])
def delete_candidate(candidate_id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect('/')
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM candidates WHERE id=%s;", (candidate_id,))
            conn.commit()
            flash("Candidate removed", "success")
            return redirect('/admin')
    finally:
        conn.close()


@app.route('/admin/toggle_election', methods=['POST'])
def toggle_election():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect('/')
    state = request.form.get('state') == 'true'
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE settings SET election_active=%s WHERE id=1;", (1 if state else 0,))
            conn.commit()
            flash("Election status updated", "success")
            return redirect('/admin')
    finally:
        conn.close()

@app.route('/results')
def results():
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT position, name, votes FROM candidates ORDER BY position, votes DESC;")
            results = cur.fetchall()
            return render_template('results.html', results=results)
    finally:
        conn.close()

if __name__ == "__main__":
    app.run(debug=True)
