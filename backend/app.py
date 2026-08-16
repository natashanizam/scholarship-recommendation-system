from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import json
import os
import secrets
from datetime import datetime
from functools import wraps

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, 'db.json')
FRONTEND_DIR = os.path.join(BASE_DIR, '..', 'frontend')

DEFAULT_ADMIN_PASSWORD = 'admin123'  # documented in README — change after first login

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path='')
CORS(app)


# ---------------------------------------------------------------------------
# "Database" helpers — everything reads/writes the whole JSON file each call.
# ---------------------------------------------------------------------------

def read_db():
    with open(DB_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def write_db(data):
    with open(DB_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


def ensure_admin_initialized():
    """First run: turn the placeholder admin password into a real hash."""
    db = read_db()
    if db['admin']['password'] == 'PLACEHOLDER_WILL_BE_SET_BY_SCRIPT':
        db['admin']['password'] = generate_password_hash(DEFAULT_ADMIN_PASSWORD)
        write_db(db)


def safe_student(student):
    """Strip the password hash before a student record ever reaches the client."""
    return {k: v for k, v in student.items() if k != 'password'}


# ---------------------------------------------------------------------------
# Admin auth — simple bearer token issued on login, stored server-side.
# Good enough for a course project; a production system would use JWT + expiry.
# ---------------------------------------------------------------------------

def require_admin(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth = request.headers.get('Authorization', '')
        token = auth.replace('Bearer ', '').strip()
        db = read_db()
        if not token or token != db['admin'].get('token'):
            return jsonify({'error': 'Admin authentication required.'}), 401
        return fn(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# Eligibility engine — evaluates a student profile against a scholarship's
# admin-defined criteria list. Each criterion is {field, operator, value, label}.
# ---------------------------------------------------------------------------

def evaluate_criterion(student, criterion):
    field = criterion['field']
    operator = criterion['operator']
    target = criterion['value']
    student_value = student.get(field)

    if operator == 'min':
        try:
            passed = float(student_value or 0) >= float(target)
        except (TypeError, ValueError):
            passed = False
        return passed, student_value

    if operator == 'max':
        try:
            passed = float(student_value or 0) <= float(target)
        except (TypeError, ValueError):
            passed = False
        return passed, student_value

    if operator == 'equals':
        passed = str(student_value or '').strip().lower() == str(target).strip().lower()
        return passed, student_value

    if operator == 'contains':
        passed = str(target).strip().lower() in str(student_value or '').strip().lower()
        return passed, student_value

    if operator == 'required':
        passed = bool(str(student_value or '').strip())
        return passed, student_value

    return True, student_value


def check_eligibility(student, scholarship):
    """Returns (is_eligible: bool, breakdown: list of per-criterion results)."""
    breakdown = []
    all_passed = True
    for criterion in scholarship.get('eligibilityCriteria', []):
        passed, student_value = evaluate_criterion(student, criterion)
        if not passed:
            all_passed = False
        breakdown.append({
            'label': criterion.get('label', criterion['field']),
            'field': criterion['field'],
            'operator': criterion['operator'],
            'requiredValue': criterion['value'],
            'yourValue': student_value if student_value not in (None, '') else '—',
            'passed': passed
        })
    return all_passed, breakdown


def soft_match_score(student, scholarship):
    """Ranking signal among already-eligible scholarships: department/field/country/level fit."""
    score, max_score = 0, 4
    if scholarship.get('department') == 'Any' or scholarship.get('department') == student.get('department'):
        score += 1
    if scholarship.get('field') == 'Any' or scholarship.get('field', '').lower() == student.get('field', '').lower():
        score += 1
    if scholarship.get('country') == 'Any' or scholarship.get('country', '').lower() == student.get('country', '').lower():
        score += 1
    if scholarship.get('level', '').lower() == student.get('level', '').lower():
        score += 1
    return round((score / max_score) * 100)


# ---------------------------------------------------------------------------
# Serve frontend
# ---------------------------------------------------------------------------

@app.route('/')
def serve_index():
    return send_from_directory(FRONTEND_DIR, 'index.html')


@app.route('/<path:path>')
def serve_static(path):
    return send_from_directory(FRONTEND_DIR, path)


# ---------------------------------------------------------------------------
# Student authentication & profile
# ---------------------------------------------------------------------------

STUDENT_PROFILE_FIELDS = [
    'studentId', 'name', 'department', 'semester', 'cgpa', 'creditsCompleted',
    'familyIncome', 'gender', 'disability', 'extracurricular',
    'researchExperience', 'skills', 'certificates', 'country', 'level', 'field'
]


@app.route('/api/register', methods=['POST'])
def register():
    body = request.get_json() or {}
    name = body.get('name')
    email = body.get('email')
    password = body.get('password')

    if not name or not email or not password:
        return jsonify({'error': 'Name, email and password are required.'}), 400

    db = read_db()
    if any(s['email'].lower() == email.lower() for s in db['students']):
        return jsonify({'error': 'An account with this email already exists.'}), 400

    new_student = {
        'id': db['nextStudentId'],
        'email': email,
        'password': generate_password_hash(password),
        'studentId': body.get('studentId', ''),
        'name': name,
        'department': body.get('department', 'CSE'),
        'semester': int(body.get('semester') or 1),
        'cgpa': float(body.get('cgpa') or 0),
        'creditsCompleted': int(body.get('creditsCompleted') or 0),
        'familyIncome': float(body.get('familyIncome') or 0),
        'gender': body.get('gender', ''),
        'disability': body.get('disability', ''),
        'extracurricular': body.get('extracurricular', ''),
        'researchExperience': body.get('researchExperience', ''),
        'skills': body.get('skills', ''),
        'certificates': body.get('certificates', ''),
        'country': body.get('country') or 'Bangladesh',
        'level': body.get('level') or 'Undergraduate',
        'field': body.get('field') or 'Computer Science',
        'savedScholarships': [],
        'recentlyViewed': [],
        'applications': []
    }

    db['students'].append(new_student)
    db['nextStudentId'] += 1
    write_db(db)

    return jsonify({'message': 'Registration successful', 'student': safe_student(new_student)})


@app.route('/api/login', methods=['POST'])
def login():
    body = request.get_json() or {}
    email = body.get('email', '')
    password = body.get('password', '')

    db = read_db()
    student = next((s for s in db['students'] if s['email'].lower() == email.lower()), None)

    if not student or not check_password_hash(student['password'], password):
        return jsonify({'error': 'Invalid email or password.'}), 401

    return jsonify({'message': 'Login successful', 'student': safe_student(student)})


@app.route('/api/students/<int:student_id>', methods=['GET'])
def get_student(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404
    return jsonify(safe_student(student))


@app.route('/api/students/<int:student_id>/profile', methods=['PUT'])
def update_profile(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    body = request.get_json() or {}
    for field in STUDENT_PROFILE_FIELDS:
        if field in body:
            if field in ('cgpa', 'familyIncome'):
                student[field] = float(body[field] or 0)
            elif field in ('semester', 'creditsCompleted'):
                student[field] = int(body[field] or 0)
            else:
                student[field] = body[field]

    write_db(db)
    return jsonify({'message': 'Profile updated', 'student': safe_student(student)})


# ---------------------------------------------------------------------------
# Admin authentication
# ---------------------------------------------------------------------------

@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    body = request.get_json() or {}
    username = body.get('username', '')
    password = body.get('password', '')

    db = read_db()
    admin = db['admin']

    if username != admin['username'] or not check_password_hash(admin['password'], password):
        return jsonify({'error': 'Invalid admin username or password.'}), 401

    token = secrets.token_hex(24)
    admin['token'] = token
    write_db(db)

    return jsonify({'message': 'Admin login successful', 'token': token})


@app.route('/api/admin/logout', methods=['POST'])
@require_admin
def admin_logout():
    db = read_db()
    db['admin']['token'] = None
    write_db(db)
    return jsonify({'message': 'Logged out'})


# ---------------------------------------------------------------------------
# Scholarship browsing, search, filter, sort
# ---------------------------------------------------------------------------

def scholarship_card(s):
    """Trimmed view used in list/search results (full detail comes from the detail route)."""
    return {
        'id': s['id'], 'title': s['title'], 'provider': s['provider'], 'category': s['category'],
        'department': s['department'], 'country': s['country'], 'level': s['level'], 'field': s['field'],
        'amount': s['amount'], 'deadline': s['deadline'], 'numberOfAwards': s['numberOfAwards'],
        'status': s['status'], 'views': s.get('views', 0), 'createdAt': s.get('createdAt', ''),
        'description': s.get('description', '')
    }


@app.route('/api/scholarships', methods=['GET'])
def get_scholarships():
    db = read_db()
    include_closed = request.args.get('include_closed') == '1'
    results = db['scholarships'] if include_closed else [s for s in db['scholarships'] if s['status'] == 'open']

    q = request.args.get('q', '').strip().lower()
    if q:
        results = [s for s in results if q in s['title'].lower() or q in s['department'].lower() or q in s['provider'].lower()]

    category = request.args.get('category')
    if category:
        results = [s for s in results if s['category'] == category]

    department = request.args.get('department')
    if department:
        results = [s for s in results if s['department'] == 'Any' or s['department'].lower() == department.lower()]

    country = request.args.get('country')
    if country:
        results = [s for s in results if s['country'] == 'Any' or s['country'].lower() == country.lower()]

    level = request.args.get('level')
    if level:
        results = [s for s in results if s['level'].lower() == level.lower()]

    gpa = request.args.get('gpa')
    if gpa:
        try:
            gpa_val = float(gpa)
            results = [
                s for s in results
                if not any(c['field'] == 'cgpa' and c['operator'] == 'min' and gpa_val < c['value']
                           for c in s.get('eligibilityCriteria', []))
            ]
        except ValueError:
            pass

    sort = request.args.get('sort', 'newest')
    if sort == 'deadline':
        results = sorted(results, key=lambda s: s['deadline'])
    elif sort == 'amount':
        results = sorted(results, key=lambda s: s.get('amountValue', 0), reverse=True)
    elif sort == 'popularity':
        results = sorted(results, key=lambda s: s.get('views', 0), reverse=True)
    else:  # newest
        results = sorted(results, key=lambda s: s.get('createdAt', ''), reverse=True)

    return jsonify([scholarship_card(s) for s in results])


@app.route('/api/scholarships/<int:scholarship_id>', methods=['GET'])
def get_scholarship(scholarship_id):
    db = read_db()
    scholarship = next((s for s in db['scholarships'] if s['id'] == scholarship_id), None)
    if not scholarship:
        return jsonify({'error': 'Scholarship not found.'}), 404

    scholarship['views'] = scholarship.get('views', 0) + 1

    result = dict(scholarship)

    student_id = request.args.get('studentId')
    if student_id:
        student = next((s for s in db['students'] if s['id'] == int(student_id)), None)
        if student:
            is_eligible, breakdown = check_eligibility(student, scholarship)
            result['eligibility'] = {'isEligible': is_eligible, 'breakdown': breakdown}
            result['isSaved'] = scholarship_id in student.get('savedScholarships', [])
            result['hasApplied'] = any(a['scholarshipId'] == scholarship_id for a in student.get('applications', []))

            recently = student.setdefault('recentlyViewed', [])
            recently = [rid for rid in recently if rid != scholarship_id]
            recently.insert(0, scholarship_id)
            student['recentlyViewed'] = recently[:10]

    write_db(db)
    return jsonify(result)


# ---------------------------------------------------------------------------
# Admin: manage scholarships (add / edit / delete / activate / deactivate)
# ---------------------------------------------------------------------------

REQUIRED_SCHOLARSHIP_FIELDS = ['title', 'provider', 'category', 'deadline']


@app.route('/api/scholarships', methods=['POST'])
@require_admin
def add_scholarship():
    body = request.get_json() or {}
    missing = [f for f in REQUIRED_SCHOLARSHIP_FIELDS if not body.get(f)]
    if missing:
        return jsonify({'error': f"Missing required field(s): {', '.join(missing)}"}), 400

    db = read_db()
    new_scholarship = {
        'id': db['nextScholarshipId'],
        'title': body['title'],
        'provider': body['provider'],
        'category': body['category'],
        'department': body.get('department') or 'Any',
        'country': body.get('country') or 'Any',
        'level': body.get('level') or 'Undergraduate',
        'field': body.get('field') or 'Any',
        'description': body.get('description', ''),
        'amount': body.get('amount', 'N/A'),
        'amountValue': float(body.get('amountValue') or 0),
        'deadline': body['deadline'],
        'numberOfAwards': int(body.get('numberOfAwards') or 1),
        'requiredDocuments': body.get('requiredDocuments', []),
        'eligibilityCriteria': body.get('eligibilityCriteria', []),
        'status': 'open',
        'views': 0,
        'createdAt': datetime.now().strftime('%Y-%m-%d')
    }

    db['scholarships'].append(new_scholarship)
    db['nextScholarshipId'] += 1
    write_db(db)

    return jsonify({'message': 'Scholarship added successfully', 'scholarship': new_scholarship})


@app.route('/api/scholarships/<int:scholarship_id>', methods=['PUT'])
@require_admin
def edit_scholarship(scholarship_id):
    db = read_db()
    scholarship = next((s for s in db['scholarships'] if s['id'] == scholarship_id), None)
    if not scholarship:
        return jsonify({'error': 'Scholarship not found.'}), 404

    body = request.get_json() or {}
    editable = ['title', 'provider', 'category', 'department', 'country', 'level', 'field',
                'description', 'amount', 'amountValue', 'deadline', 'numberOfAwards',
                'requiredDocuments', 'eligibilityCriteria']
    for field in editable:
        if field in body:
            scholarship[field] = body[field]

    write_db(db)
    return jsonify({'message': 'Scholarship updated', 'scholarship': scholarship})


@app.route('/api/scholarships/<int:scholarship_id>', methods=['DELETE'])
@require_admin
def delete_scholarship(scholarship_id):
    db = read_db()
    before = len(db['scholarships'])
    db['scholarships'] = [s for s in db['scholarships'] if s['id'] != scholarship_id]
    if len(db['scholarships']) == before:
        return jsonify({'error': 'Scholarship not found.'}), 404

    write_db(db)
    return jsonify({'message': 'Scholarship deleted'})


@app.route('/api/scholarships/<int:scholarship_id>/status', methods=['PUT'])
@require_admin
def update_status(scholarship_id):
    db = read_db()
    scholarship = next((s for s in db['scholarships'] if s['id'] == scholarship_id), None)
    if not scholarship:
        return jsonify({'error': 'Scholarship not found.'}), 404

    body = request.get_json() or {}
    scholarship['status'] = 'closed' if body.get('status') == 'closed' else 'open'
    write_db(db)
    return jsonify({'message': 'Status updated', 'scholarship': scholarship})


# ---------------------------------------------------------------------------
# Recommendations — eligible scholarships (per admin criteria), ranked by soft-fit
# ---------------------------------------------------------------------------

@app.route('/api/recommendations/<int:student_id>', methods=['GET'])
def get_recommendations(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    today = datetime.now().strftime('%Y-%m-%d')
    scored = []

    for s in db['scholarships']:
        if s['status'] != 'open' or s['deadline'] < today:
            continue
        is_eligible, _ = check_eligibility(student, s)
        if not is_eligible:
            continue
        entry = scholarship_card(s)
        entry['matchPercent'] = soft_match_score(student, s)
        scored.append(entry)

    scored.sort(key=lambda x: x['matchPercent'], reverse=True)
    return jsonify(scored)


# ---------------------------------------------------------------------------
# Save / bookmark, recently viewed, applications
# ---------------------------------------------------------------------------

@app.route('/api/students/<int:student_id>/save/<int:scholarship_id>', methods=['POST'])
def save_scholarship(student_id, scholarship_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    if scholarship_id not in student['savedScholarships']:
        student['savedScholarships'].append(scholarship_id)
        write_db(db)
    return jsonify({'message': 'Scholarship saved', 'savedScholarships': student['savedScholarships']})


@app.route('/api/students/<int:student_id>/save/<int:scholarship_id>', methods=['DELETE'])
def unsave_scholarship(student_id, scholarship_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    student['savedScholarships'] = [sid for sid in student['savedScholarships'] if sid != scholarship_id]
    write_db(db)
    return jsonify({'message': 'Scholarship removed from saved', 'savedScholarships': student['savedScholarships']})


@app.route('/api/students/<int:student_id>/saved', methods=['GET'])
def get_saved(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    saved = [scholarship_card(s) for s in db['scholarships'] if s['id'] in student['savedScholarships']]
    return jsonify(saved)


@app.route('/api/students/<int:student_id>/recently-viewed', methods=['GET'])
def get_recently_viewed(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    by_id = {s['id']: s for s in db['scholarships']}
    recent = [scholarship_card(by_id[rid]) for rid in student.get('recentlyViewed', []) if rid in by_id]
    return jsonify(recent)


@app.route('/api/scholarships/<int:scholarship_id>/apply/<int:student_id>', methods=['POST'])
def apply_scholarship(scholarship_id, student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    scholarship = next((s for s in db['scholarships'] if s['id'] == scholarship_id), None)
    if not student or not scholarship:
        return jsonify({'error': 'Student or scholarship not found.'}), 404

    if any(a['scholarshipId'] == scholarship_id for a in student['applications']):
        return jsonify({'message': 'Already applied', 'applications': student['applications']})

    student['applications'].append({
        'scholarshipId': scholarship_id,
        'title': scholarship['title'],
        'appliedAt': datetime.now().strftime('%Y-%m-%d'),
        'status': 'Submitted'
    })
    write_db(db)
    return jsonify({'message': 'Application submitted', 'applications': student['applications']})


@app.route('/api/students/<int:student_id>/applications', methods=['GET'])
def get_applications(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404
    return jsonify(student.get('applications', []))


# ---------------------------------------------------------------------------
# Dashboard aggregate + public stats
# ---------------------------------------------------------------------------

PROFILE_OPTIONAL_FIELDS = ['familyIncome', 'gender', 'disability', 'extracurricular',
                           'researchExperience', 'skills', 'certificates']


@app.route('/api/dashboard/<int:student_id>', methods=['GET'])
def get_dashboard(student_id):
    db = read_db()
    student = next((s for s in db['students'] if s['id'] == student_id), None)
    if not student:
        return jsonify({'error': 'Student not found.'}), 404

    today = datetime.now().strftime('%Y-%m-%d')
    eligible = [s for s in db['scholarships'] if s['status'] == 'open' and s['deadline'] >= today
                and check_eligibility(student, s)[0]]

    saved_and_recommended_ids = set(student['savedScholarships']) | {s['id'] for s in eligible}
    upcoming = sorted(
        [s for s in db['scholarships'] if s['id'] in saved_and_recommended_ids and s['deadline'] >= today],
        key=lambda s: s['deadline']
    )[:5]

    filled = sum(1 for f in PROFILE_OPTIONAL_FIELDS if str(student.get(f, '')).strip())
    profile_completion = round((filled / len(PROFILE_OPTIONAL_FIELDS)) * 100)

    return jsonify({
        'activeApplications': len(student.get('applications', [])),
        'recommendedCount': len(eligible),
        'upcomingDeadlines': [scholarship_card(s) for s in upcoming],
        'profileCompletion': profile_completion
    })


@app.route('/api/stats', methods=['GET'])
def get_stats():
    db = read_db()
    open_scholarships = [s for s in db['scholarships'] if s['status'] == 'open']
    return jsonify({
        'totalScholarships': len(open_scholarships),
        'totalStudents': len(db['students']),
        'totalDistributed': sum(s.get('amountValue', 0) for s in db['scholarships']),
        'partnerOrganizations': len(set(s['provider'] for s in db['scholarships']))
    })


if __name__ == '__main__':
    ensure_admin_initialized()
    print('Scholarship Recommendation System running at http://localhost:5000')
    print(f"Admin login -> username: admin | password: {DEFAULT_ADMIN_PASSWORD}")
    app.run(host='0.0.0.0', port=5000, debug=True)
