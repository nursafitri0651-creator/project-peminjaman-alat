import os
import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, make_response
from flask_mysqldb import MySQL
from openpyxl import Workbook
from io import BytesIO
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = 'kunci_rahasia_sistem_peminjaman'

app.config['MYSQL_HOST'] = '127.0.0.1'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = ''
app.config['MYSQL_DB'] = 'db_peminjaman'

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'static', 'uploads')
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

mysql = MySQL(app)

TARIF_PRAKTIKUM_PER_JAM = 2000
TARIF_MANDIRI_PER_HARI = 5000

@app.context_processor
def inject_notif():
    jumlah_notif = 0
    if 'id_user' in session and session['role'] in ['admin', 'kepala_lab']:
        cur = mysql.connection.cursor()
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE admin_notified=0")
        jumlah_notif = cur.fetchone()[0]
        cur.close()
    return dict(jumlah_notif=jumlah_notif)

def hitung_denda_otomatis():
    cur = mysql.connection.cursor()
    hari_ini = datetime.date.today()
    cur.execute("SELECT id_peminjaman, tanggal_kembali, kategori_pinjam FROM peminjaman WHERE status = 'Dipinjam' AND tanggal_kembali < %s", (hari_ini,))
    data_lewat = cur.fetchall()
    for pinjam in data_lewat:
        id_pinjam = pinjam[0]
        tgl_kembali = pinjam[1]
        kategori = pinjam[2] if pinjam[2] else 'Pinjam Mandiri'
        selisih_hari = (hari_ini - tgl_kembali).days
        if kategori == 'Praktikum':
            selisih_jam = max(1, selisih_hari * 24)
            total_denda = selisih_jam * TARIF_PRAKTIKUM_PER_JAM
        else:
            total_denda = selisih_hari * TARIF_MANDIRI_PER_HARI
        cur.execute("UPDATE peminjaman SET denda = %s, status_denda = 'Belum Lunas' WHERE id_peminjaman = %s", (total_denda, id_pinjam))
        mysql.connection.commit()
    cur.close()

@app.route('/')
def landing():
    return render_template('landing.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'id_user' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        nim = request.form['nim']
        nama = request.form['nama']
        username = request.form['username']
        password = request.form['password']
        cur = mysql.connection.cursor()
        cur.execute("SELECT * FROM users WHERE username=%s", (username,))
        cek_user = cur.fetchone()
        if cek_user:
            flash('Username "{}" sudah dipakai, pilih yang lain!'.format(username), 'danger')
            cur.close()
        else:
            cur.execute("INSERT INTO users (nama_lengkap, nim, username, password, role) VALUES (%s, %s, %s, %s, 'mahasiswa')", (nama, nim, username, password))
            mysql.connection.commit()
            cur.close()
            flash('Registrasi berhasil, silakan login menggunakan Nama Pendek', 'success')
            return redirect('/login')
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'id_user' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        cur = mysql.connection.cursor()
        cur.execute("SELECT * FROM users WHERE username=%s AND password=%s", (username, password))
        user = cur.fetchone()
        cur.close()
        if user:
            session['id_user'] = user[0]
            session['nama'] = user[1]
            session['role'] = user[5]
            flash('Login berhasil!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Username atau Password salah', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Anda telah logout', 'info')
    return redirect('/')

@app.route('/dashboard')
def dashboard():
    if 'id_user' not in session:
        return redirect('/login')
    hitung_denda_otomatis()
    role = session['role']
    cur = mysql.connection.cursor()
    if role == 'admin':
        cur.execute("SELECT COUNT(*) FROM alat"); total_alat = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE status='Disetujui' OR status='Dipinjam'"); menunggu = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE status='Dikembalikan'"); disetujui = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(denda), 0) FROM peminjaman WHERE status_denda='Belum Lunas'"); total_denda = cur.fetchone()[0]
        cur.execute("SELECT p.id_peminjaman, u.nama_lengkap, p.tanggal_pinjam, p.tanggal_kembali, p.status, a.nama_alat, d.jumlah, p.denda FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat ORDER BY p.id_peminjaman DESC LIMIT 5")
        recent_peminjaman = cur.fetchall()
        cur.execute("SELECT status, COUNT(*) FROM peminjaman GROUP BY status"); grafik_status = cur.fetchall()
        cur.execute("SELECT kondisi, COUNT(*) FROM alat GROUP BY kondisi"); grafik_kondisi = cur.fetchall()
        cur.close()
        return render_template('dashboard.html', total_alat=total_alat, menunggu=menunggu, disetujui=disetujui, total_denda=total_denda, recent_peminjaman=recent_peminjaman, grafik_status=grafik_status, grafik_kondisi=grafik_kondisi, now=datetime.datetime.now())
    elif role == 'kepala_lab':
        cur.execute("SELECT COUNT(*) FROM peminjaman"); total_peminjaman = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE status='Dikembalikan'"); dikembalikan = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE status='Disetujui' OR status='Dipinjam'"); menunggu = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(denda), 0) FROM peminjaman WHERE status_denda='Belum Lunas'"); total_denda = cur.fetchone()[0]
        cur.execute("SELECT u.nama_lengkap, a.nama_alat, p.tanggal_kembali, DATEDIFF(CURDATE(), p.tanggal_kembali) as terlambat, p.denda, p.status_denda FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.denda > 0 ORDER BY p.denda DESC")
        data_denda = cur.fetchall()
        cur.execute("SELECT status, COUNT(*) FROM peminjaman GROUP BY status"); grafik_status = cur.fetchall()
        cur.execute("SELECT a.nama_alat, SUM(d.jumlah) as total_pinjam FROM detail_peminjaman d JOIN alat a ON d.id_alat = a.id_alat GROUP BY a.id_alat ORDER BY total_pinjam DESC LIMIT 5")
        grafik_alat = cur.fetchall()
        cur.close()
        return render_template('dashboard.html', total_peminjaman=total_peminjaman, dikembalikan=dikembalikan, menunggu=menunggu, total_denda=total_denda, data_denda=data_denda, grafik_status=grafik_status, grafik_alat=grafik_alat, now=datetime.datetime.now())
    else:
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE id_user=%s AND status='Disetujui'", (session['id_user'],)); my_menunggu = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE id_user=%s AND status='Dipinjam'", (session['id_user'],)); my_dipinjam = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(denda), 0) FROM peminjaman WHERE id_user=%s AND status_denda='Belum Lunas'", (session['id_user'],)); my_denda = cur.fetchone()[0]
        cur.execute("SELECT p.id_peminjaman, u.nama_lengkap, p.tanggal_pinjam, p.tanggal_kembali, p.status, a.nama_alat, d.jumlah, p.denda FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_user = %s ORDER BY p.id_peminjaman DESC", (session['id_user'],))
        my_peminjaman = cur.fetchall()
        cur.close()
        return render_template('dashboard.html', my_menunggu=my_menunggu, my_dipinjam=my_dipinjam, my_denda=my_denda, my_peminjaman=my_peminjaman, now=datetime.datetime.now())

@app.route('/alat', methods=['GET', 'POST'])
def alat():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    if request.method == 'POST':
        nama_alat = request.form['nama_alat']
        kategori = request.form['kategori']
        jumlah_baik = request.form['jumlah_baik']
        jumlah_rusak = request.form['jumlah_rusak']
        jumlah_total = int(jumlah_baik) + int(jumlah_rusak)
        jumlah_tersedia = int(jumlah_baik)
        if int(jumlah_rusak) == 0: kondisi = 'Baik'
        elif int(jumlah_baik) == 0: kondisi = 'Tidak Baik'
        else: kondisi = 'Sebagian Baik'
        gambar = request.files.get('gambar')
        nama_gambar = ''
        if gambar and gambar.filename != '':
            nama_gambar = secure_filename(gambar.filename)
            gambar.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_gambar))
        cur.execute("INSERT INTO alat (nama_alat, kategori, jumlah_total, jumlah_tersedia, jumlah_baik, jumlah_rusak, kondisi, gambar) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (nama_alat, kategori, jumlah_total, jumlah_tersedia, jumlah_baik, jumlah_rusak, kondisi, nama_gambar))
        mysql.connection.commit()
        flash('Data alat berhasil ditambahkan', 'success')
    cur.execute("SELECT * FROM alat ORDER BY id_alat DESC")
    data_alat = cur.fetchall()
    cur.close()
    return render_template('alat.html', data_alat=data_alat)

@app.route('/edit_alat/<int:id>', methods=['GET', 'POST'])
def edit_alat(id):
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    if request.method == 'POST':
        nama_alat = request.form['nama_alat']
        kategori = request.form['kategori']
        jumlah_baik = request.form['jumlah_baik']
        jumlah_rusak = request.form['jumlah_rusak']
        jumlah_total = int(jumlah_baik) + int(jumlah_rusak)
        cur.execute("SELECT jumlah_total, jumlah_tersedia FROM alat WHERE id_alat=%s", (id,))
        lama = cur.fetchone()
        sedang_dipinjam = lama[0] - lama[1]
        jumlah_tersedia_baru = int(jumlah_baik) - sedang_dipinjam
        if jumlah_tersedia_baru < 0: jumlah_tersedia_baru = 0
        if int(jumlah_rusak) == 0: kondisi = 'Baik'
        elif int(jumlah_baik) == 0: kondisi = 'Tidak Baik'
        else: kondisi = 'Sebagian Baik'
        gambar = request.files.get('gambar')
        if gambar and gambar.filename != '':
            nama_gambar = secure_filename(gambar.filename)
            gambar.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_gambar))
            cur.execute("UPDATE alat SET nama_alat=%s, kategori=%s, jumlah_total=%s, jumlah_tersedia=%s, jumlah_baik=%s, jumlah_rusak=%s, kondisi=%s, gambar=%s WHERE id_alat=%s", (nama_alat, kategori, jumlah_total, jumlah_tersedia_baru, jumlah_baik, jumlah_rusak, kondisi, nama_gambar, id))
        else:
            cur.execute("UPDATE alat SET nama_alat=%s, kategori=%s, jumlah_total=%s, jumlah_tersedia=%s, jumlah_baik=%s, jumlah_rusak=%s, kondisi=%s WHERE id_alat=%s", (nama_alat, kategori, jumlah_total, jumlah_tersedia_baru, jumlah_baik, jumlah_rusak, kondisi, id))
        mysql.connection.commit()
        cur.close()
        flash('Data alat berhasil diupdate', 'success')
        return redirect('/alat')
    cur.execute("SELECT * FROM alat WHERE id_alat=%s", (id,))
    alat = cur.fetchone()
    cur.close()
    return render_template('edit_alat.html', alat=alat)

@app.route('/hapus_alat/<int:id>')
def hapus_alat(id):
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    cur.execute("DELETE FROM alat WHERE id_alat=%s", (id,))
    mysql.connection.commit()
    cur.close()
    flash('Data alat berhasil dihapus', 'success')
    return redirect('/alat')

@app.route('/inventaris')
def inventaris():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    cur.execute("SELECT id_alat, nama_alat, kategori, jumlah_total, jumlah_baik, jumlah_rusak, jumlah_tersedia, kondisi FROM alat ORDER BY kategori, nama_alat")
    data_inventaris = cur.fetchall()
    cur.execute("SELECT COUNT(*) FROM alat WHERE jumlah_rusak > 0"); alat_rusak = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(jumlah_rusak), 0) FROM alat"); total_rusak = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(jumlah_baik), 0) FROM alat"); total_baik = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(jumlah_total), 0) FROM alat"); total_seluruh = cur.fetchone()[0]
    cur.execute("SELECT kategori, COUNT(*) as jumlah_jenis, SUM(jumlah_total) as total_unit, SUM(jumlah_baik) as total_baik, SUM(jumlah_rusak) as total_rusak FROM alat GROUP BY kategori ORDER BY kategori")
    per_kategori = cur.fetchall()
    cur.close()
    return render_template('inventaris.html', data_inventaris=data_inventaris, alat_rusak=alat_rusak, total_rusak=total_rusak, total_baik=total_baik, total_seluruh=total_seluruh, per_kategori=per_kategori)

@app.route('/cetak_inventaris')
def cetak_inventaris():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    cur.execute("SELECT id_alat, nama_alat, kategori, jumlah_total, jumlah_baik, jumlah_rusak, jumlah_tersedia, kondisi FROM alat ORDER BY kategori, nama_alat")
    data = cur.fetchall()
    cur.execute("SELECT COALESCE(SUM(jumlah_rusak), 0) FROM alat"); total_rusak = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(jumlah_baik), 0) FROM alat"); total_baik = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(jumlah_total), 0) FROM alat"); total_seluruh = cur.fetchone()[0]
    cur.close()
    html = "<div style='font-family: Arial; padding: 20px;'><h2 style='text-align: center;'>LAPORAN INVENTARIS ALAT LABORATORIUM</h2><p style='text-align: center; font-size: 12px;'>Dicetak: {}</p><p style='font-size: 12px;'><strong>Ringkasan:</strong> Total Unit = {}, Baik = {}, Rusak = {}</p><br><table border='1' cellpadding='5' cellspacing='0' style='width: 100%; border-collapse: collapse; font-size: 12px;'><tr style='background-color: #f2f2f2; text-align: center;'><th>ID</th><th>Nama Alat</th><th>Kategori</th><th>Total</th><th>Baik</th><th>Rusak</th><th>Tersedia</th><th>Kondisi</th></tr>".format(datetime.datetime.now().strftime('%d/%m/%Y %H:%M'), total_seluruh, total_baik, total_rusak)
    for row in data:
        html += "<tr style='text-align:center;'><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(row[0], row[1], row[2] if row[2] else '-', row[3], row[4], row[5], row[6], row[7] if row[7] else '-')
    html += "</table><br><script>window.print();</script></div>"
    return html

@app.route('/peminjaman', methods=['GET', 'POST'])
def peminjaman():
    if 'id_user' not in session:
        return redirect('/login')
    hitung_denda_otomatis()
    cur = mysql.connection.cursor()
    role = session['role']
    if request.method == 'POST' and role == 'mahasiswa':
        id_alat = request.form['id_alat']
        jumlah = request.form['jumlah']
        tanggal_pinjam = request.form['tanggal_pinjam']
        tanggal_kembali = request.form['tanggal_kembali']
        keperluan = request.form['keperluan']
        tanggal_ambil = request.form['tanggal_ambil']
        jam_ambil = request.form['jam_ambil']
        kategori_pinjam = request.form['kategori_pinjam']
        waktu_kembali = request.form.get('waktu_kembali')
        cur.execute("SELECT COUNT(*) FROM peminjaman WHERE id_user=%s AND status_denda='Belum Lunas'", (session['id_user'],))
        ada_denda = cur.fetchone()[0]
        cur.execute("SELECT jumlah_tersedia FROM alat WHERE id_alat=%s", (id_alat,))
        stok = cur.fetchone()[0]
        if stok >= int(jumlah) and ada_denda == 0:
            status_akhir = 'Disetujui'
            cur.execute("UPDATE alat SET jumlah_tersedia = jumlah_tersedia - %s WHERE id_alat=%s", (jumlah, id_alat))
            mysql.connection.commit()
            flash('Peminjaman <strong>DIPERSETUJUI OTOMATIS</strong>. Silakan cetak struk dan ambil barang sesuai jadwal.', 'success')
        else:
            status_akhir = 'Ditolak'
            if ada_denda > 0:
                flash('Peminjaman <strong>DITOLAK OTOMATIS</strong>. Anda memiliki tanggungan denda yang belum dibayar.', 'danger')
            else:
                flash('Peminjaman <strong>DITOLAK OTOMATIS</strong>. Stok tidak mencukupi.', 'danger')
        cur.execute("INSERT INTO peminjaman (id_user, tanggal_pinjam, tanggal_kembali, waktu_kembali, keperluan, tanggal_ambil, jam_ambil, kategori_pinjam, status, denda, status_denda, diproses_oleh, admin_notified) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 'Lunas', 'Sistem', 0)", (session['id_user'], tanggal_pinjam, tanggal_kembali, waktu_kembali, keperluan, tanggal_ambil, jam_ambil, kategori_pinjam, status_akhir))
        mysql.connection.commit()
        id_peminjaman = cur.lastrowid
        cur.execute("INSERT INTO detail_peminjaman (id_peminjaman, id_alat, jumlah) VALUES (%s, %s, %s)", (id_peminjaman, id_alat, jumlah))
        mysql.connection.commit()
        cur.close()
        return redirect('/peminjaman')
    data_alat = []
    if role == 'mahasiswa':
        cur.execute("SELECT id_alat, nama_alat, jumlah_tersedia FROM alat WHERE jumlah_tersedia > 0")
        data_alat = cur.fetchall()
    base_query = "SELECT p.id_peminjaman, u.nama_lengkap, p.tanggal_pinjam, p.tanggal_kembali, p.status, a.nama_alat, d.jumlah, p.denda, p.diproses_oleh, p.tanggal_ambil, TIME_FORMAT(p.jam_ambil, '%%H:%%i') AS jam_ambil, p.foto_ambil, p.foto_kembali, p.kategori_pinjam, TIME_FORMAT(p.waktu_kembali, '%%H:%%i') AS waktu_kembali FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat "
    if role == 'mahasiswa':
        cur.execute(base_query + " WHERE p.id_user = %s ORDER BY p.id_peminjaman DESC", (session['id_user'],))
    else:
        cur.execute("UPDATE peminjaman SET admin_notified=1 WHERE admin_notified=0")
        mysql.connection.commit()
        cur.execute(base_query + " ORDER BY p.id_peminjaman DESC")
    data_peminjaman = cur.fetchall()
    cur.close()
    return render_template('peminjaman.html', data_alat=data_alat, data_peminjaman=data_peminjaman, role=role)

@app.route('/verifikasi_ambil/<int:id>', methods=['POST'])
def verifikasi_ambil(id):
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    foto = request.files.get('foto_ambil')
    if foto and foto.filename != '':
        nama_foto = secure_filename(foto.filename)
        nama_foto = "ambil_" + str(id) + '_' + nama_foto
        foto.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_foto))
        cur.execute("UPDATE peminjaman SET status='Dipinjam', foto_ambil=%s, tgl_diambil=NOW() WHERE id_peminjaman=%s", (nama_foto, id))
        mysql.connection.commit()
        flash('Barang berhasil diverifikasi diambil!', 'success')
    else:
        flash('Wajib mengunggah foto bukti pengambilan!', 'danger')
    cur.close()
    return redirect('/peminjaman')

@app.route('/verifikasi_kembali/<int:id>', methods=['POST'])
def verifikasi_kembali(id):
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']:
        return redirect('/dashboard')
    cur = mysql.connection.cursor()
    foto = request.files.get('foto_kembali')
    if foto and foto.filename != '':
        nama_foto = secure_filename(foto.filename)
        nama_foto = "kembali_" + str(id) + '_' + nama_foto
        foto.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_foto))
        cur.execute("SELECT d.id_alat, d.jumlah FROM detail_peminjaman d WHERE d.id_peminjaman=%s", (id,))
        detail = cur.fetchall()
        for row in detail:
            cur.execute("UPDATE alat SET jumlah_tersedia = jumlah_tersedia + %s WHERE id_alat=%s", (row[1], row[0]))
        cur.execute("UPDATE peminjaman SET status='Dikembalikan', foto_kembali=%s, tgl_dikembalikan=NOW() WHERE id_peminjaman=%s", (nama_foto, id))
        mysql.connection.commit()
        flash('Barang berhasil diverifikasi dikembalikan!', 'success')
    else:
        flash('Wajib mengunggah foto bukti pengembalian!', 'danger')
    cur.close()
    return redirect('/peminjaman')

@app.route('/cetak_struk/<int:id>')
def cetak_struk(id):
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    cur.execute("SELECT p.id_peminjaman, u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, DATE_FORMAT(p.tanggal_pinjam, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_kembali, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_ambil, '%%d/%%m/%%Y'), TIME_FORMAT(p.jam_ambil, '%%H:%%i'), COALESCE(p.keperluan, '-'), COALESCE(p.kategori_pinjam, 'Pinjam Mandiri'), TIME_FORMAT(p.waktu_kembali, '%%H:%%i') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_peminjaman = %s", (id,))
    data = cur.fetchone()
    cur.close()
    if not data: return "Data tidak ditemukan"
    html = "<div style='width: 400px; margin: 20px auto; font-family: Arial; padding: 20px; border: 2px solid #000;'><h2 style='text-align: center;'>STRUK BUKTI PEMINJAMAN</h2><p style='text-align: center;'>Laboratorium Praktikum</p><hr><p><strong>No. Transaksi:</strong> TRX-{:04d}</p><p><strong>Dicetak:</strong> {}</p><br><h4>Data Peminjam</h4><p><strong>Nama:</strong> {}</p><p><strong>NIM:</strong> {}</p><br><h4>Detail Peminjaman</h4><p><strong>Alat:</strong> {}</p><p><strong>Jumlah:</strong> {}</p><p><strong>Kategori:</strong> {}</p><p><strong>Tgl Pinjam:</strong> {}</p><p><strong>Tgl Kembali:</strong> {}</p><p><strong>Jadwal Ambil:</strong> {} {}</p><p><strong>Keperluan:</strong> {}</p><br><p><em>* Denda: Rp 2.000/jam (Praktikum) atau Rp 5.000/hari (Mandiri)</em></p><br><p style='text-align: center;'><strong>Tunjukkan struk ini kepada petugas saat pengambilan barang.</strong></p></div><script>window.print();</script>".format(data[0], datetime.datetime.now().strftime('%d/%m/%Y %H:%M'), data[1], data[2], data[3], data[4], data[10], data[5], data[6], data[7], data[8], data[9])
    return html

@app.route('/cetak_nota/<int:id>')
def cetak_nota(id):
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    cur.execute("SELECT p.id_peminjaman, u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, DATE_FORMAT(p.tanggal_pinjam, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_kembali, '%%d/%%m/%%Y'), DATE_FORMAT(p.tgl_diambil, '%%d/%%m/%%Y'), DATE_FORMAT(p.tgl_dikembalikan, '%%d/%%m/%%Y'), COALESCE(p.denda, 0), COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_peminjaman = %s", (id,))
    data = cur.fetchone()
    cur.close()
    if not data: return "Data tidak ditemukan"
    html = "<div style='width: 400px; margin: 20px auto; font-family: Arial; padding: 20px; border: 2px solid #000;'><h2 style='text-align: center;'>NOTA PENGEMBALIAN BARANG</h2><p style='text-align: center;'>Laboratorium Praktikum</p><hr><p><strong>No. Transaksi:</strong> TRX-{:04d}</p><p><strong>Dicetak:</strong> {}</p><br><h4>Data Peminjam</h4><p><strong>Nama:</strong> {}</p><p><strong>NIM:</strong> {}</p><br><h4>Detail Pengembalian</h4><p><strong>Alat:</strong> {}</p><p><strong>Jumlah:</strong> {}</p><p><strong>Kategori:</strong> {}</p><p><strong>Tgl Pinjam:</strong> {}</p><p><strong>Tgl Kembali:</strong> {}</p><p><strong>Aktual Pengambilan:</strong> {}</p><p><strong>Aktual Pengembalian:</strong> {}</p><br><h4 style='color: red;'>Denda: Rp {:,.0f}</h4><br><p style='text-align: center;'><strong>Barang telah diterima kembali dalam keadaan lengkap.</strong></p></div><script>window.print();</script>".format(data[0], datetime.datetime.now().strftime('%d/%m/%Y %H:%M'), data[1], data[2], data[3], data[4], data[10], data[5], data[6], data[7], data[8], data[9])
    return html

@app.route('/laporan')
def laporan():
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    role = session['role']
    if role == 'mahasiswa':
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_user = %s ORDER BY p.id_peminjaman DESC", (session['id_user'],))
    else:
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat ORDER BY p.id_peminjaman DESC")
    laporan = cur.fetchall()
    cur.close()
    return render_template('laporan.html', laporan=laporan)

@app.route('/cetak_laporan')
def cetak_laporan():
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    role = session['role']
    if role == 'mahasiswa':
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_user = %s ORDER BY p.id_peminjaman DESC", (session['id_user'],))
    else:
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat ORDER BY p.id_peminjaman DESC")
    laporan = cur.fetchall()
    cur.close()
    html = "<div style='font-family: Arial; padding: 20px;'><h2 style='text-align: center;'>LAPORAN PEMINJAMAN ALAT PRAKTIKUM</h2><table border='1' cellpadding='5' cellspacing='0' style='width: 100%; border-collapse: collapse; font-size: 12px;'><tr style='background-color: #f2f2f2; text-align: center;'><th>No</th><th>Peminjam</th><th>NIM</th><th>Nama Alat</th><th>Jml</th><th>Tgl Pinjam</th><th>Tgl Kembali</th><th>Kategori</th><th>Status</th><th>Denda</th></tr>"
    for i, l in enumerate(laporan, 1):
        html += "<tr style='text-align:center;'><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(i, l[0], l[1], l[2], l[3], l[4] if l[4] else '-', l[5] if l[5] else '-', l[8], l[6], l[7] if l[7] else 0)
    html += "</table><br><script>window.print();</script></div>"
    return html

@app.route('/laporan_harian', methods=['GET', 'POST'])
def laporan_harian():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']: return redirect('/dashboard')
    tanggal_filter = request.form.get('tanggal') if request.method == 'POST' else datetime.date.today().strftime('%Y-%m-%d')
    cur = mysql.connection.cursor()
    cur.execute("SELECT COUNT(DISTINCT id_user) FROM peminjaman WHERE DATE(tanggal_pinjam) = %s", (tanggal_filter,)); total_orang = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM peminjaman WHERE DATE(tanggal_pinjam) = %s", (tanggal_filter,)); total_transaksi = cur.fetchone()[0]
    cur.execute("SELECT p.id_peminjaman, u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, DATE_FORMAT(p.tanggal_pinjam, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_kembali, '%%d/%%m/%%Y'), COALESCE(DATE_FORMAT(p.tanggal_ambil, '%%d/%%m/%%Y'), '-'), TIME_FORMAT(p.jam_ambil, '%%H:%%i'), TIME_FORMAT(p.waktu_kembali, '%%H:%%i'), p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE DATE(p.tanggal_pinjam) = %s ORDER BY p.id_peminjaman ASC", (tanggal_filter,))
    data_harian = cur.fetchall()
    cur.close()
    hari = ['Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu']
    tgl_obj = datetime.datetime.strptime(tanggal_filter, '%Y-%m-%d')
    nama_hari = hari[tgl_obj.weekday()]
    tgl_format = tgl_obj.strftime('%d %B %Y')
    return render_template('laporan_harian.html', data_harian=data_harian, total_orang=total_orang, total_transaksi=total_transaksi, tanggal_filter=tanggal_filter, nama_hari=nama_hari, tgl_format=tgl_format)

@app.route('/cetak_laporan_harian', methods=['POST'])
def cetak_laporan_harian():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']: return redirect('/dashboard')
    tanggal_filter = request.form.get('tanggal')
    if not tanggal_filter: tanggal_filter = datetime.date.today().strftime('%Y-%m-%d')
    cur = mysql.connection.cursor()
    cur.execute("SELECT COUNT(DISTINCT id_user) FROM peminjaman WHERE DATE(tanggal_pinjam) = %s", (tanggal_filter,)); total_orang = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM peminjaman WHERE DATE(tanggal_pinjam) = %s", (tanggal_filter,)); total_transaksi = cur.fetchone()[0]
    cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, DATE_FORMAT(p.tanggal_pinjam, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_kembali, '%%d/%%m/%%Y'), COALESCE(DATE_FORMAT(p.tanggal_ambil, '%%d/%%m/%%Y'), '-'), TIME_FORMAT(p.jam_ambil, '%%H:%%i'), TIME_FORMAT(p.waktu_kembali, '%%H:%%i'), p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE DATE(p.tanggal_pinjam) = %s ORDER BY p.id_peminjaman ASC", (tanggal_filter,))
    data = cur.fetchall()
    cur.close()
    hari = ['Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu']
    tgl_obj = datetime.datetime.strptime(tanggal_filter, '%Y-%m-%d')
    nama_hari = hari[tgl_obj.weekday()]
    tgl_format = tgl_obj.strftime('%d %B %Y')
    html = "<div style='font-family: Arial; padding: 20px;'><h2 style='text-align: center;'>LAPORAN HARIAN PEMINJAMAN ALAT</h2><p style='text-align: center;'>Laboratorium Praktikum</p><div style='background:#f0f0f0; padding:10px; border:1px solid #ccc; margin-bottom:15px;'><strong>Hari/Tanggal: {}</strong><br><strong>Total Peminjam: {} Orang</strong> | <strong>Total Transaksi: {}</strong></div><table border='1' cellpadding='5' cellspacing='0' style='width: 100%; border-collapse: collapse; font-size: 12px;'><tr style='background-color: #f2f2f2; text-align: center;'><th>No</th><th>Peminjam</th><th>NIM</th><th>Nama Alat</th><th>Jml</th><th>Jadwal Ambil</th><th>Jadwal Kembali</th><th>Status</th><th>Denda</th></tr>".format(nama_hari + ', ' + tgl_format, total_orang, total_transaksi)
    for i, l in enumerate(data, 1):
        jadwal_ambil = str(l[6]) + ' ' + str(l[7]) if l[7] != '-' else str(l[6])
        if l[11] == 'Praktikum' and l[8]: jadwal_kembali = str(l[5]) + ' ' + str(l[8])
        else: jadwal_kembali = str(l[5])
        html += "<tr style='text-align:center;'><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(i, l[0], l[1], l[2], l[3], jadwal_ambil, jadwal_kembali, l[9], l[10] if l[10] else 0)
    html += "</table><br><div style='margin-top:50px; text-align:right;'><p>Kepala Laboratorium</p><br><br><p>________________________</p></div><script>window.print();</script></div>"
    return html

@app.route('/cetak_excel')
def cetak_excel():
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    role = session['role']
    if role == 'mahasiswa':
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE p.id_user = %s ORDER BY p.id_peminjaman DESC", (session['id_user'],))
    else:
        cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, p.tanggal_pinjam, p.tanggal_kembali, p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat ORDER BY p.id_peminjaman DESC")
    laporan = cur.fetchall()
    cur.close()
    wb = Workbook()
    ws = wb.active
    ws.title = "Laporan Peminjaman"
    ws.append(['No', 'Peminjam', 'NIM', 'Nama Alat', 'Jumlah', 'Tgl Pinjam', 'Tgl Kembali', 'Kategori', 'Status', 'Denda'])
    for i, l in enumerate(laporan, 1):
        ws.append([i, l[0], l[1], l[2], l[3], str(l[4]) if l[4] else '-', str(l[5]) if l[5] else '-', l[8], l[6], l[7] if l[7] else 0])
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    response = make_response(output.getvalue())
    response.headers.set('Content-Disposition', 'attachment', filename='laporan_peminjaman.xlsx')
    response.headers.set('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return response

@app.route('/cetak_excel_harian', methods=['POST'])
def cetak_excel_harian():
    if 'id_user' not in session or session['role'] not in ['admin', 'kepala_lab']: return redirect('/dashboard')
    tanggal_filter = request.form.get('tanggal')
    if not tanggal_filter: tanggal_filter = datetime.date.today().strftime('%Y-%m-%d')
    cur = mysql.connection.cursor()
    cur.execute("SELECT u.nama_lengkap, u.nim, a.nama_alat, d.jumlah, DATE_FORMAT(p.tanggal_pinjam, '%%d/%%m/%%Y'), DATE_FORMAT(p.tanggal_kembali, '%%d/%%m/%%Y'), COALESCE(DATE_FORMAT(p.tanggal_ambil, '%%d/%%m/%%Y'), '-'), TIME_FORMAT(p.jam_ambil, '%%H:%%i'), TIME_FORMAT(p.waktu_kembali, '%%H:%%i'), p.status, p.denda, COALESCE(p.kategori_pinjam, 'Pinjam Mandiri') FROM peminjaman p JOIN users u ON p.id_user = u.id_user JOIN detail_peminjaman d ON p.id_peminjaman = d.id_peminjaman JOIN alat a ON d.id_alat = a.id_alat WHERE DATE(p.tanggal_pinjam) = %s ORDER BY p.id_peminjaman ASC", (tanggal_filter,))
    data = cur.fetchall()
    cur.close()
    wb = Workbook()
    ws = wb.active
    ws.title = "Laporan Harian"
    ws.merge_cells('A1:J1')
    ws['A1'] = 'LAPORAN HARIAN PEMINJAMAN ALAT'
    ws['A1'].font = ws['A1'].font.copy(bold=True, size=14)
    ws.merge_cells('A2:J2')
    ws['A2'] = 'Tanggal: ' + tanggal_filter
    ws.append(['No', 'Peminjam', 'NIM', 'Nama Alat', 'Jumlah', 'Jadwal Ambil', 'Jadwal Kembali', 'Kategori', 'Status', 'Denda'])
    for i, l in enumerate(data, 1):
        jadwal_ambil = str(l[6]) + ' ' + str(l[7]) if l[7] != '-' else str(l[6])
        if l[11] == 'Praktikum' and l[8]: jadwal_kembali = str(l[5]) + ' ' + str(l[8])
        else: jadwal_kembali = str(l[5])
        ws.append([i, l[0], l[1], l[2], l[3], jadwal_ambil, jadwal_kembali, l[11], l[9], l[10] if l[10] else 0])
    for col in ws.columns:
        max_length = 0
        col_letter = col[0].column_letter
        for cell in col:
            try:
                if len(str(cell.value)) > max_length: max_length = len(str(cell.value))
            except: pass
        ws.column_dimensions[col_letter].width = max_length + 2
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    response = make_response(output.getvalue())
    response.headers.set('Content-Disposition', 'attachment', filename='laporan_harian_' + tanggal_filter + '.xlsx')
    response.headers.set('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return response

# ==========================================
# KATALOG ALAT UNTUK MAHASISWA
# ==========================================
@app.route('/katalog')
def katalog():
    if 'id_user' not in session:
        return redirect('/login')
    cur = mysql.connection.cursor()
    # Mahasiswa hanya boleh lihat nama, kategori, gambar, DAN STATUS TERSEDIA/TIDAK (tanpa angka)
    cur.execute("SELECT id_alat, nama_alat, kategori, gambar, CASE WHEN jumlah_tersedia > 0 THEN 'Tersedia' ELSE 'Tidak Tersedia' END AS status FROM alat ORDER BY kategori, nama_alat")
    data_alat = cur.fetchall()
    
    cur.execute("SELECT DISTINCT kategori FROM alat ORDER BY kategori")
    daftar_kategori = [row[0] for row in cur.fetchall()]
    cur.close()
    return render_template('katalog.html', data_alat=data_alat, daftar_kategori=daftar_kategori)
@app.route('/profil')
def profil():
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM users WHERE id_user=%s", (session['id_user'],))
    profil = cur.fetchone()
    cur.close()
    return render_template('profil.html', profil=profil)

@app.route('/edit_profil', methods=['GET', 'POST'])
def edit_profil():
    if 'id_user' not in session: return redirect('/login')
    cur = mysql.connection.cursor()
    id_user = session['id_user']
    if request.method == 'POST':
        email = request.form['email']
        no_hp = request.form['no_hp']
        foto = request.files.get('foto')
        if foto and foto.filename != '':
            nama_foto = secure_filename(foto.filename)
            nama_foto = str(id_user) + '_' + nama_foto
            foto.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_foto))
            cur.execute("UPDATE users SET email=%s, no_hp=%s, foto_profil=%s WHERE id_user=%s", (email, no_hp, nama_foto, id_user))
        else:
            cur.execute("UPDATE users SET email=%s, no_hp=%s WHERE id_user=%s", (email, no_hp, id_user))
        mysql.connection.commit()
        cur.close()
        flash('Profil berhasil diperbarui!', 'success')
        return redirect('/profil')
    cur.execute("SELECT * FROM users WHERE id_user=%s", (id_user,))
    profil = cur.fetchone()
    cur.close()
    return render_template('edit_profil.html', profil=profil)

if __name__ == '__main__':
    app.run(debug=True)