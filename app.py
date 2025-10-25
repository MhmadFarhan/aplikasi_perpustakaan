from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_mysqldb import MySQL
from datetime import datetime, timedelta
import secrets
from functools import wraps

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)

# MySQL Configuration
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = ''
app.config['MYSQL_DB'] = 'perpustakaan'
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'

mysql = MySQL(app)

# Dummy users (consider moving to database in production)
USERS = {
    'admin': {'password': 'admin123', 'role': 'admin', 'name': 'Admin'},
    'petugas': {'password': 'petugas123', 'role': 'petugas', 'name': 'Petugas'}
}

# Helper functions
def get_db_connection():
    """Create and return a database connection with cursor"""
    conn = mysql.connection
    cur = conn.cursor()
    return conn, cur

def close_db_connection(cur):
    """Close database cursor"""
    if cur:
        cur.close()

def execute_query(query, params=None, fetch_one=False):
    """Execute a database query with error handling"""
    conn, cur = get_db_connection()
    try:
        cur.execute(query, params or ())
        conn.commit()
        return cur.fetchone() if fetch_one else cur.fetchall()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        close_db_connection(cur)

# Decorators
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user' not in session:
            flash('Silakan login terlebih dahulu', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def role_required(role):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user' not in session or session['user']['role'] != role:
                flash('Anda tidak memiliki akses ke halaman ini', 'error')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# Routes
@app.route('/')
def index():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user' in session:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = USERS.get(username)
        if user and user['password'] == password:
            session['user'] = {
                'username': username,
                'role': user['role'],
                'name': user['name']
            }
            flash('Login berhasil', 'success')
            return redirect(url_for('dashboard'))
        flash('Username atau password salah', 'error')

    return render_template('login.html', hide_sidebar=True)

@app.route('/logout')
def logout():
    session.pop('user', None)
    flash('Anda telah logout', 'success')
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    # Get basic stats
    stats = execute_query("""
        SELECT 
            (SELECT COUNT(*) FROM anggota) as total_anggota,
            (SELECT COUNT(*) FROM buku) as total_buku,
            (SELECT COUNT(*) FROM peminjaman WHERE tanggal_kembali IS NULL) as total_peminjaman
    """, fetch_one=True)

    # Monthly borrowing data
    bulan_labels = []
    peminjaman_data = []
    for i in range(11, -1, -1):
        tanggal = datetime.now() - timedelta(days=30 * i)
        label = tanggal.strftime('%b %Y')
        total = execute_query("""
            SELECT COUNT(*) as total
            FROM peminjaman
            WHERE MONTH(tanggal_pinjam) = %s AND YEAR(tanggal_pinjam) = %s
        """, (tanggal.month, tanggal.year), fetch_one=True)['total']
        bulan_labels.append(label)
        peminjaman_data.append(total)

    # Popular books
    popular_books = execute_query("""
        SELECT b.judul, COUNT(p.id_peminjaman) as jumlah_peminjaman
        FROM buku b
        LEFT JOIN detail_peminjaman d ON b.id_buku = d.id_buku
        LEFT JOIN peminjaman p ON d.id_peminjaman = p.id_peminjaman
        GROUP BY b.id_buku
        ORDER BY jumlah_peminjaman DESC
        LIMIT 5
    """)

    return render_template("dashboard.html",
        total_anggota=stats['total_anggota'],
        total_buku=stats['total_buku'],
        total_peminjaman=stats['total_peminjaman'],
        bulan_labels=bulan_labels,
        peminjaman_data=peminjaman_data,
        buku_labels=[row['judul'] for row in popular_books],
        buku_data=[row['jumlah_peminjaman'] for row in popular_books]
    )

@app.route('/anggota', methods=['GET', 'POST'])
@login_required
def anggota():
    if request.method == 'POST':
        nama = request.form['nama']
        alamat = request.form['alamat']
        tanggal_daftar = datetime.today().strftime('%Y-%m-%d')

        try:
            execute_query(
                "INSERT INTO anggota (nama, alamat, tanggal_daftar) VALUES (%s, %s, %s)",
                (nama, alamat, tanggal_daftar)
            )
            flash('Anggota baru berhasil ditambahkan', 'success')
        except Exception as e:
            flash(f'Gagal menambahkan anggota: {str(e)}', 'danger')
        return redirect(url_for('anggota'))

    anggota_list = execute_query("SELECT * FROM anggota ORDER BY id_anggota ASC")
    return render_template('anggota.html', anggota=anggota_list)

@app.route('/buku')
@login_required
def buku():
    books = execute_query("""
        SELECT b.*,
               COALESCE(SUM(
                   CASE 
                       WHEN p.tanggal_kembali IS NULL THEN d.jumlah 
                       ELSE 0 
                   END
               ), 0) AS jumlah_dipinjam
        FROM buku b
        LEFT JOIN detail_peminjaman d ON b.id_buku = d.id_buku
        LEFT JOIN peminjaman p ON d.id_peminjaman = p.id_peminjaman
        GROUP BY b.id_buku
        ORDER BY b.id_buku ASC
    """)
    return render_template('buku.html', buku=books)

@app.route('/tambah_buku', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def tambah_buku():
    if request.method == 'POST':
        try:
            execute_query(
                "INSERT INTO buku (judul, pengarang, tahun_terbit, stok) VALUES (%s, %s, %s, %s)",
                (request.form['judul'], request.form['pengarang'], request.form['tahun'], request.form['stok'])
            )
            flash('Buku berhasil ditambahkan', 'success')
            return redirect(url_for('buku'))
        except Exception as e:
            flash(f'Gagal menambahkan buku: {str(e)}', 'danger')
    
    return render_template('tambah_buku.html')

@app.route('/peminjaman', methods=['GET', 'POST'])
@login_required
def peminjaman():
    if request.method == 'POST':
        try:
            id_anggota = request.form['id_anggota']
            id_buku = request.form['id_buku']
            jumlah = int(request.form['jumlah'])
            
            # Check book availability
            book = execute_query(
                "SELECT stok FROM buku WHERE id_buku = %s", 
                (id_buku,), 
                fetch_one=True
            )
            
            if not book:
                flash('Buku tidak ditemukan', 'danger')
                return redirect(url_for('peminjaman'))
                
            if jumlah > book['stok']:
                flash('Stok buku tidak mencukupi', 'danger')
                return redirect(url_for('peminjaman'))
            
            # Start transaction
            conn, cur = get_db_connection()
            
            # Create borrowing record
            cur.execute(
                "INSERT INTO peminjaman (id_anggota, tanggal_pinjam) VALUES (%s, %s)",
                (id_anggota, datetime.today().strftime('%Y-%m-%d'))
            )
            id_peminjaman = cur.lastrowid
            
            # Add borrowing details
            cur.execute(
                "INSERT INTO detail_peminjaman (id_peminjaman, id_buku, jumlah) VALUES (%s, %s, %s)",
                (id_peminjaman, id_buku, jumlah)
            )
            
            # Update book stock
            cur.execute(
                "UPDATE buku SET stok = stok - %s WHERE id_buku = %s",
                (jumlah, id_buku)
            )
            
            conn.commit()
            flash('Peminjaman berhasil dicatat', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Terjadi kesalahan: {str(e)}', 'danger')
        finally:
            close_db_connection(cur)
        return redirect(url_for('peminjaman'))
    
    # Get data for form
    anggota_list = execute_query("SELECT id_anggota, nama FROM anggota ORDER BY nama ASC")
    available_books = execute_query("SELECT id_buku, judul, stok FROM buku WHERE stok > 0 ORDER BY judul ASC")
    active_loans = execute_query("""
        SELECT 
            p.id_peminjaman, 
            a.nama as nama_anggota, 
            b.judul as judul_buku, 
            d.jumlah, 
            p.tanggal_pinjam,
            p.tanggal_kembali,
            b.id_buku,
            a.id_anggota
        FROM peminjaman p
        JOIN anggota a ON p.id_anggota = a.id_anggota
        JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman
        JOIN buku b ON d.id_buku = b.id_buku
        WHERE p.tanggal_kembali IS NULL
        ORDER BY p.tanggal_pinjam DESC
    """)
    
    return render_template('peminjaman.html', 
                         anggota=anggota_list, 
                         buku=available_books, 
                         peminjaman_aktif=active_loans)

@app.route('/pengembalian/<int:id_peminjaman>', methods=['POST'])
@login_required
def pengembalian(id_peminjaman):
    try:
        # Get borrowing details
        detail = execute_query(
            "SELECT id_buku, jumlah FROM detail_peminjaman WHERE id_peminjaman = %s",
            (id_peminjaman,),
            fetch_one=True
        )
        
        if not detail:
            flash('Data peminjaman tidak ditemukan', 'danger')
            return redirect(url_for('peminjaman'))
        
        # Start transaction
        conn, cur = get_db_connection()
        
        # Update book stock
        cur.execute(
            "UPDATE buku SET stok = stok + %s WHERE id_buku = %s",
            (detail['jumlah'], detail['id_buku'])
        )
        
        # Update return date
        cur.execute(
            "UPDATE peminjaman SET tanggal_kembali = %s WHERE id_peminjaman = %s",
            (datetime.today().strftime('%Y-%m-%d'), id_peminjaman)
        )
        
        conn.commit()
        flash('Buku berhasil dikembalikan', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Terjadi kesalahan: {str(e)}', 'danger')
    finally:
        close_db_connection(cur)
    
    return redirect(url_for('peminjaman'))

@app.route('/laporan')
@login_required
@role_required('admin')
def laporan():
    loan_report = execute_query("""
        SELECT a.nama, b.judul, p.tanggal_pinjam, p.tanggal_kembali, d.jumlah
        FROM peminjaman p
        JOIN anggota a ON p.id_anggota = a.id_anggota
        JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman
        JOIN buku b ON d.id_buku = b.id_buku
        ORDER BY p.tanggal_pinjam DESC, p.id_peminjaman DESC
    """)
    
    popular_books = execute_query("""
        SELECT b.judul, COUNT(*) as jumlah_peminjaman
        FROM detail_peminjaman d
        JOIN buku b ON d.id_buku = b.id_buku
        GROUP BY b.id_buku
        ORDER BY jumlah_peminjaman DESC
        LIMIT 5
    """)
    
    return render_template('laporan.html', 
                         laporan_peminjaman=loan_report,
                         buku_populer=popular_books)

@app.route('/cari_buku', methods=['GET'])
@login_required
def cari_buku():
    keyword = request.args.get('keyword', '')
    results = execute_query("""
        SELECT * FROM buku 
        WHERE judul LIKE %s OR pengarang LIKE %s
    """, (f"%{keyword}%", f"%{keyword}%"))
    
    return render_template('buku.html', buku=results, keyword=keyword)

if __name__ == '__main__':
    app.run(debug=True)