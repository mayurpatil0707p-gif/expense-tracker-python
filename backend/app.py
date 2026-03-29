import os
import sqlite3
import datetime
import random
import string
import hashlib
import secrets
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
import bcrypt
from werkzeug.utils import secure_filename
import time

app = Flask(__name__, static_folder='../frontend', static_url_path='')
CORS(app)

# Configuration
app.config['JWT_SECRET_KEY'] = 'smartfinance_secret_key_2024'
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5MB
app.config['JWT_ACCESS_TOKEN_EXPIRES'] = False  # Token never expires (for simplicity)

jwt = JWTManager(app)

# Create upload folder if not exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# ============ DATABASE SETUP ============
DATABASE = 'database.db'

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        # Users table
        conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                phone TEXT,
                password TEXT NOT NULL,
                profilePic TEXT,
                resetToken TEXT,
                resetTokenExpiry INTEGER,
                createdAt TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Transactions table
        conn.execute('''
            CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY,
                userId TEXT NOT NULL,
                amount REAL NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('income', 'expense')),
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                notes TEXT,
                date TIMESTAMP NOT NULL,
                isRecurring INTEGER DEFAULT 0,
                recurringPeriod TEXT,
                createdAt TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (userId) REFERENCES users(id) ON DELETE CASCADE
            )
        ''')
        
        # Recurring table
        conn.execute('''
            CREATE TABLE IF NOT EXISTS recurring (
                id TEXT PRIMARY KEY,
                userId TEXT NOT NULL,
                amount REAL NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('income', 'expense')),
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                notes TEXT,
                period TEXT NOT NULL,
                lastAdded TIMESTAMP,
                nextDue TIMESTAMP NOT NULL,
                isActive INTEGER DEFAULT 1,
                FOREIGN KEY (userId) REFERENCES users(id) ON DELETE CASCADE
            )
        ''')
        
        conn.commit()
    print("✅ Database initialized")

# Initialize database
init_db()

# ============ HELPER FUNCTIONS ============
def get_period_ms(period):
    if period == 'daily':
        return 24 * 60 * 60 * 1000
    elif period == 'weekly':
        return 7 * 24 * 60 * 60 * 1000
    elif period == 'monthly':
        return 30 * 24 * 60 * 60 * 1000
    elif period == 'yearly':
        return 365 * 24 * 60 * 60 * 1000
    return 30 * 24 * 60 * 60 * 1000

# ============ EMAIL CONFIGURATION ============
EMAIL_USER = 'mayurpatil0707p@gmail.com'
EMAIL_PASS = 'bvovxhoxgetgdqaz'

def send_email(to_email, subject, html_content):
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = f"SmartFinance Tracker <{EMAIL_USER}>"
        msg['To'] = to_email
        
        html_part = MIMEText(html_content, 'html')
        msg.attach(html_part)
        
        server = smtplib.SMTP_SSL('smtp.gmail.com', 465)
        server.login(EMAIL_USER, EMAIL_PASS)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        print(f"Email error: {e}")
        return False

# ============ AUTH DECORATOR ============
def auth_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.headers.get('Authorization', '').replace('Bearer ', '')
        if not token:
            return jsonify({'error': 'Access denied'}), 401
        try:
            from flask_jwt_extended import decode_token
            decoded = decode_token(token)
            request.user_id = decoded['sub']
        except:
            return jsonify({'error': 'Invalid token'}), 401
        return f(*args, **kwargs)
    return decorated

# ============ SERVE FRONTEND ============
@app.route('/')
def serve_index():
    return send_from_directory('../frontend', 'index.html')

@app.route('/reset-password.html')
def serve_reset():
    return send_from_directory('../frontend', 'reset-password.html')

# ============ AUTH ROUTES ============

@app.route('/api/auth/register', methods=['POST'])
def register():
    try:
        data = request.json
        name = data.get('name')
        email = data.get('email')
        password = data.get('password')
        phone = data.get('phone', '')
        
        with get_db() as conn:
            existing = conn.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
            if existing:
                return jsonify({'error': 'Email already registered'}), 400
            
            user_id = str(int(time.time() * 1000))
            hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
            
            conn.execute(
                'INSERT INTO users (id, name, email, phone, password) VALUES (?, ?, ?, ?, ?)',
                (user_id, name, email, phone, hashed)
            )
            conn.commit()
        
        access_token = create_access_token(identity=user_id)
        
        return jsonify({
            'message': 'User created successfully',
            'token': access_token,
            'user': {
                'id': user_id,
                'name': name,
                'email': email,
                'phone': phone,
                'profilePic': ''
            }
        })
    except Exception as e:
        print(f"Registration error: {e}")
        return jsonify({'error': 'Server error'}), 500

@app.route('/api/auth/login', methods=['POST'])
def login():
    try:
        data = request.json
        email = data.get('email')
        password = data.get('password')
        
        with get_db() as conn:
            user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
            if not user:
                return jsonify({'error': 'Invalid email or password'}), 401
            
            if not bcrypt.checkpw(password.encode(), user['password'].encode()):
                return jsonify({'error': 'Invalid email or password'}), 401
            
            access_token = create_access_token(identity=user['id'])
            
            return jsonify({
                'message': 'Login successful',
                'token': access_token,
                'user': {
                    'id': user['id'],
                    'name': user['name'],
                    'email': user['email'],
                    'phone': user['phone'] or '',
                    'profilePic': user['profilePic'] or ''
                }
            })
    except Exception as e:
        print(f"Login error: {e}")
        return jsonify({'error': 'Server error'}), 500

# ============ FORGOT PASSWORD ============

@app.route('/api/auth/forgot-password', methods=['POST'])
def forgot_password():
    try:
        data = request.json
        email = data.get('email')
        
        with get_db() as conn:
            user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
            if not user:
                return jsonify({'error': 'Email not found'}), 404
            
            reset_token = secrets.token_hex(32)
            reset_token_expiry = int(time.time() * 1000) + 3600000  # 1 hour
            
            conn.execute(
                'UPDATE users SET resetToken = ?, resetTokenExpiry = ? WHERE id = ?',
                (reset_token, reset_token_expiry, user['id'])
            )
            conn.commit()
            
            reset_link = f"https://expense-tracker-python.onrender.com/reset-password.html?token={reset_token}"
            
            email_html = f'''
            <div style="font-family: 'Segoe UI'; max-width: 500px; margin: auto; background: white; border-radius: 20px; overflow: hidden;">
                <div style="background: linear-gradient(135deg, #667eea, #764ba2); color: white; padding: 30px; text-align: center;">
                    <h1>💰 SmartFinance</h1>
                    <p>Password Reset Request</p>
                </div>
                <div style="padding: 30px;">
                    <p>Hello <strong>{user['name']}</strong>,</p>
                    <p>Click the button below to reset your password:</p>
                    <div style="text-align: center; margin: 30px 0;">
                        <a href="{reset_link}" style="background: linear-gradient(135deg, #667eea, #764ba2); color: white; padding: 12px 30px; text-decoration: none; border-radius: 25px;">Reset Password</a>
                    </div>
                    <p>This link expires in 1 hour.</p>
                </div>
                <div style="background: #f8f9fa; padding: 20px; text-align: center; color: #666; font-size: 12px;">
                    <p>SmartFinance Tracker - Track. Save. Grow.</p>
                </div>
            </div>
            '''
            
            send_email(email, '🔐 Reset Your SmartFinance Password', email_html)
            
            return jsonify({'message': 'Password reset link sent to your email!'})
    except Exception as e:
        print(f"Forgot password error: {e}")
        return jsonify({'error': 'Failed to send reset email'}), 500

@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    try:
        data = request.json
        token = data.get('token')
        new_password = data.get('newPassword')
        
        with get_db() as conn:
            user = conn.execute(
                'SELECT * FROM users WHERE resetToken = ? AND resetTokenExpiry > ?',
                (token, int(time.time() * 1000))
            ).fetchone()
            
            if not user:
                return jsonify({'error': 'Invalid or expired reset token'}), 400
            
            hashed = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            conn.execute(
                'UPDATE users SET password = ?, resetToken = NULL, resetTokenExpiry = NULL WHERE id = ?',
                (hashed, user['id'])
            )
            conn.commit()
            
            return jsonify({'message': 'Password reset successful!'})
    except Exception as e:
        print(f"Reset password error: {e}")
        return jsonify({'error': 'Failed to reset password'}), 500

# ============ PROFILE ROUTES ============

@app.route('/api/profile/upload-pic', methods=['POST'])
@auth_required
def upload_pic():
    try:
        if 'profilePic' not in request.files:
            return jsonify({'error': 'No file uploaded'}), 400
        
        file = request.files['profilePic']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        filename = secure_filename(f"{int(time.time() * 1000)}{file.filename}")
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        profile_pic_url = f"https://expense-tracker-python.onrender.com/uploads/{filename}"
        
        with get_db() as conn:
            conn.execute('UPDATE users SET profilePic = ? WHERE id = ?', (profile_pic_url, request.user_id))
            conn.commit()
        
        return jsonify({'profilePic': profile_pic_url})
    except Exception as e:
        print(f"Upload error: {e}")
        return jsonify({'error': 'Upload failed'}), 500

@app.route('/api/profile/update-name', methods=['PUT'])
@auth_required
def update_name():
    try:
        data = request.json
        name = data.get('name')
        
        with get_db() as conn:
            conn.execute('UPDATE users SET name = ? WHERE id = ?', (name, request.user_id))
            conn.commit()
        
        return jsonify({'name': name})
    except Exception as e:
        return jsonify({'error': 'Update failed'}), 500

# ============ TRANSACTION ROUTES ============

@app.route('/api/transactions', methods=['GET'])
@auth_required
def get_transactions():
    try:
        with get_db() as conn:
            transactions = conn.execute(
                'SELECT * FROM transactions WHERE userId = ? ORDER BY date DESC',
                (request.user_id,)
            ).fetchall()
            
            result = [dict(row) for row in transactions]
            return jsonify(result)
    except Exception as e:
        print(f"Get transactions error: {e}")
        return jsonify({'error': 'Server error'}), 500

@app.route('/api/transactions', methods=['POST'])
@auth_required
def add_transaction():
    try:
        data = request.json
        transaction_id = str(int(time.time() * 1000))
        
        with get_db() as conn:
            conn.execute('''
                INSERT INTO transactions (id, userId, amount, type, category, description, notes, date, isRecurring, recurringPeriod)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                transaction_id, request.user_id, data['amount'], data['type'],
                data['category'], data['description'], data.get('notes', ''),
                data.get('date') or datetime.datetime.now().isoformat(),
                1 if data.get('isRecurring') else 0,
                data.get('recurringPeriod')
            ))
            
            if data.get('isRecurring') and data.get('recurringPeriod'):
                recurring_id = str(int(time.time() * 1000) + 1)
                next_due = datetime.datetime.now() + datetime.timedelta(milliseconds=get_period_ms(data['recurringPeriod']))
                conn.execute('''
                    INSERT INTO recurring (id, userId, amount, type, category, description, notes, period, lastAdded, nextDue)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    recurring_id, request.user_id, data['amount'], data['type'],
                    data['category'], data['description'], data.get('notes', ''),
                    data['recurringPeriod'], datetime.datetime.now().isoformat(), next_due.isoformat()
                ))
            
            conn.commit()
            
            new_transaction = conn.execute('SELECT * FROM transactions WHERE id = ?', (transaction_id,)).fetchone()
            return jsonify(dict(new_transaction)), 201
    except Exception as e:
        print(f"Add transaction error: {e}")
        return jsonify({'error': 'Server error'}), 500

@app.route('/api/transactions/<transaction_id>', methods=['PUT'])
@auth_required
def update_transaction(transaction_id):
    try:
        data = request.json
        
        with get_db() as conn:
            conn.execute('''
                UPDATE transactions 
                SET amount = ?, type = ?, category = ?, description = ?, notes = ?, date = ?
                WHERE id = ? AND userId = ?
            ''', (
                data['amount'], data['type'], data['category'],
                data['description'], data.get('notes', ''),
                data.get('date') or datetime.datetime.now().isoformat(),
                transaction_id, request.user_id
            ))
            conn.commit()
            
            updated = conn.execute('SELECT * FROM transactions WHERE id = ?', (transaction_id,)).fetchone()
            return jsonify(dict(updated))
    except Exception as e:
        return jsonify({'error': 'Edit error'}), 500

@app.route('/api/transactions/<transaction_id>', methods=['DELETE'])
@auth_required
def delete_transaction(transaction_id):
    try:
        with get_db() as conn:
            conn.execute('DELETE FROM transactions WHERE id = ? AND userId = ?', (transaction_id, request.user_id))
            conn.execute('DELETE FROM recurring WHERE id = ? AND userId = ?', (transaction_id, request.user_id))
            conn.commit()
        
        return jsonify({'message': 'Transaction deleted'})
    except Exception as e:
        return jsonify({'error': 'Delete error'}), 500

# ============ RECURRING ROUTES ============

@app.route('/api/recurring', methods=['GET'])
@auth_required
def get_recurring():
    try:
        with get_db() as conn:
            recurring = conn.execute(
                'SELECT * FROM recurring WHERE userId = ? AND isActive = 1',
                (request.user_id,)
            ).fetchall()
            return jsonify([dict(row) for row in recurring])
    except Exception as e:
        return jsonify({'error': 'Server error'}), 500

@app.route('/api/recurring/<recurring_id>', methods=['DELETE'])
@auth_required
def cancel_recurring(recurring_id):
    try:
        with get_db() as conn:
            conn.execute('UPDATE recurring SET isActive = 0 WHERE id = ? AND userId = ?', (recurring_id, request.user_id))
            conn.commit()
        return jsonify({'message': 'Recurring transaction cancelled'})
    except Exception as e:
        return jsonify({'error': 'Delete error'}), 500

@app.route('/api/recurring/add-due', methods=['POST'])
@auth_required
def add_due_recurring():
    try:
        now = datetime.datetime.now()
        with get_db() as conn:
            due = conn.execute(
                'SELECT * FROM recurring WHERE userId = ? AND isActive = 1 AND nextDue <= ?',
                (request.user_id, now.isoformat())
            ).fetchall()
            
            added = []
            for rec in due:
                new_id = str(int(time.time() * 1000))
                conn.execute('''
                    INSERT INTO transactions (id, userId, amount, type, category, description, notes, date, isRecurring, recurringPeriod)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    new_id, request.user_id, rec['amount'], rec['type'],
                    rec['category'], rec['description'], rec['notes'] + ' (Auto-generated)',
                    now.isoformat(), 1, rec['period']
                ))
                
                next_due = now + datetime.timedelta(milliseconds=get_period_ms(rec['period']))
                conn.execute(
                    'UPDATE recurring SET lastAdded = ?, nextDue = ? WHERE id = ?',
                    (now.isoformat(), next_due.isoformat(), rec['id'])
                )
                
                new_trans = conn.execute('SELECT * FROM transactions WHERE id = ?', (new_id,)).fetchone()
                added.append(dict(new_trans))
            
            conn.commit()
            return jsonify({'message': f'Added {len(added)} recurring transactions', 'added': added})
    except Exception as e:
        print(f"Add due recurring error: {e}")
        return jsonify({'error': 'Failed to add recurring transactions'}), 500

# ============ EMAIL REPORT ============

@app.route('/api/send-report', methods=['POST'])
@auth_required
def send_report():
    try:
        data = request.json
        user_email = data.get('userEmail')
        user_name = data.get('userName')
        total_balance = data.get('totalBalance')
        total_income = data.get('totalIncome')
        total_expense = data.get('totalExpense')
        income_count = data.get('incomeCount')
        expense_count = data.get('expenseCount')
        transactions = data.get('transactions', [])
        start_date = data.get('startDate')
        end_date = data.get('endDate')
        currency_symbol = data.get('currencySymbol', '₹')
        
        # Filter by date if provided
        filtered = transactions
        if start_date:
            filtered = [t for t in filtered if t['date'] >= start_date]
        if end_date:
            filtered = [t for t in filtered if t['date'] <= end_date]
        
        # Create transactions table
        table_rows = ''
        for t in filtered:
            color = '#4caf50' if t['type'] == 'income' else '#ff6b6b'
            sign = '+' if t['type'] == 'income' else '-'
            table_rows += f'''
                <tr style="border-bottom:1px solid #eee;">
                    <td style="padding:10px;">{datetime.datetime.fromisoformat(t['date']).strftime('%d/%m/%Y')}</td>
                    <td style="padding:10px;">{t['description']}</td>
                    <td style="padding:10px;">{t['category']}</td>
                    <td style="padding:10px;">{t.get('notes', '-')}</td>
                    <td style="padding:10px; color:{color};">{sign}{currency_symbol}{t['amount']}</td>
                </tr>
            '''
        
        financial_tip = "Excellent! You have strong savings. Consider investing!" if float(total_balance) > 50000 else \
                        "Great job! Keep building your emergency fund!" if float(total_balance) > 10000 else \
                        "You're on the right track! Try to increase savings!" if float(total_balance) > 0 else \
                        "Focus on reducing expenses and increasing income!"
        
        email_html = f'''
        <div style="font-family: 'Segoe UI'; max-width: 600px; margin: auto; background: white; border-radius: 20px; overflow: hidden;">
            <div style="background: linear-gradient(135deg, #667eea, #764ba2); color: white; padding: 30px; text-align: center;">
                <h1>💰 SmartFinance Report</h1>
                <p>{f'From {start_date} to {end_date}' if start_date else 'All Time'}</p>
            </div>
            <div style="padding: 30px;">
                <p>Hello <strong>{user_name}</strong>,</p>
                <div style="background: linear-gradient(135deg, #667eea, #764ba2); color: white; padding: 20px; border-radius: 15px; text-align: center;">
                    <div>💰 TOTAL BALANCE</div>
                    <div style="font-size: 36px;">{currency_symbol}{total_balance}</div>
                </div>
                <div style="display: flex; gap: 20px; margin: 20px 0;">
                    <div style="flex:1; background:#e8f5e9; padding:20px; border-radius:15px; text-align:center;">
                        <div>📈 INCOME</div>
                        <div style="font-size:28px; color:#4caf50;">{currency_symbol}{total_income}</div>
                        <div>{income_count} transactions</div>
                    </div>
                    <div style="flex:1; background:#ffebee; padding:20px; border-radius:15px; text-align:center;">
                        <div>📉 EXPENSE</div>
                        <div style="font-size:28px; color:#ff6b6b;">{currency_symbol}{total_expense}</div>
                        <div>{expense_count} transactions</div>
                    </div>
                </div>
                <table style="width:100%; border-collapse:collapse;">
                    <thead><tr style="background:#f8f9fa;"><th style="padding:12px;">Date</th><th>Description</th><th>Category</th><th>Notes</th><th>Amount</th></tr></thead>
                    <tbody>{table_rows}</tbody>
                </table>
                <div style="margin-top: 30px; padding: 20px; background: #f8f9fa; border-radius: 10px; text-align: center;">
                    <strong>💡 Financial Tip:</strong> {financial_tip}
                </div>
            </div>
            <div style="background:#f8f9fa; padding:20px; text-align:center; font-size:12px;">
                🚀 SmartFinance Tracker - Track. Save. Grow.
            </div>
        </div>
        '''
        
        send_email(user_email, f'📊 Financial Report - {datetime.datetime.now().strftime("%d/%m/%Y")}', email_html)
        
        return jsonify({'success': True, 'message': 'Email sent!'})
    except Exception as e:
        print(f"Email report error: {e}")
        return jsonify({'error': 'Failed to send email'}), 500

# ============ SERVE UPLOADS ============
@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))