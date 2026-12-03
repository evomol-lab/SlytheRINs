"""SlytheRINs - web interface (Flask).

Every analysis runs slytherins.py in its own subprocess and job directory, so a
large set of networks can be followed (progress + log) and cancelled from the
browser.

    python SlytheRINsGUI.py                        # http://127.0.0.1:5070
    SLYTHERINS_HOST=0.0.0.0 python SlytheRINsGUI.py   # listen on all interfaces (containers)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

from flask import Flask, abort, jsonify, render_template, request, send_file, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

FROZEN = getattr(sys, 'frozen', False)
APP_ROOT = sys._MEIPASS if FROZEN else os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, template_folder=os.path.join(APP_ROOT, 'templates'),
            static_folder=os.path.join(APP_ROOT, 'static'))
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024
# Behind a reverse proxy that serves SlytheRINs under a path (e.g. /slytherins2/), the proxy
# sends that path in X-Forwarded-Prefix: every URL of the page is then built with it.
# Without a proxy the headers are absent and nothing changes.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
# Werkzeug >= 3.1 also caps the number of form parts (default 1000); an ensemble
# can easily have more networks than that.
app.config['MAX_FORM_PARTS'] = 20000

JOBS_DIR = os.environ.get('SLYTHERINS_JOBS_DIR', os.path.abspath('slytherins_jobs'))
os.makedirs(JOBS_DIR, exist_ok=True)
RETENTION_DAYS = float(os.environ.get('SLYTHERINS_JOB_RETENTION_DAYS', '0'))   # 0 keeps every job
EXAMPLE_DIR = os.path.join(APP_ROOT, 'example_data')

EDGE_EXT = ('.txt', '.tsv', '.edges', '.zip')
JOB_ID = re.compile(r'^[0-9a-f]{12}$')
PROCS = {}   # job id -> subprocess.Popen


def job_dir(job_id):
    if not JOB_ID.match(job_id or ''):
        abort(404)
    path = os.path.join(JOBS_DIR, job_id)
    if not os.path.isdir(path):
        abort(404)
    return path


def purge_old_jobs():
    if RETENTION_DAYS <= 0:
        return
    limit = time.time() - RETENTION_DAYS * 86400
    for name in os.listdir(JOBS_DIR):
        path = os.path.join(JOBS_DIR, name)
        if JOB_ID.match(name) and os.path.isdir(path) and os.path.getmtime(path) < limit:
            shutil.rmtree(path, ignore_errors=True)


def example_count():
    if not os.path.isdir(EXAMPLE_DIR):
        return 0
    return sum(1 for f in os.listdir(EXAMPLE_DIR) if f.lower().endswith(('.txt', '.edges')))


def save_uploads(files, dest_dir):
    saved, used = [], set()
    for storage in files:
        name = secure_filename(storage.filename or '')
        if not name:
            continue
        if not name.lower().endswith(EDGE_EXT):
            raise ValueError(f'{storage.filename}: upload RING or Sauron edge files '
                             '(.txt, .tsv, .edges) or a .zip archive of them.')
        base, ext = os.path.splitext(name)
        k = 1
        while name.lower() in used:        # same name from two folders
            k += 1
            name = f'{base}_{k}{ext}'
        used.add(name.lower())
        storage.save(os.path.join(dest_dir, name))
        saved.append(name)
    if not saved:
        raise ValueError('No edge files were uploaded.')
    return saved


def number(form, key, default, lo, hi, cast=int):
    raw = form.get(key, '').strip()
    if raw == '':
        return default
    try:
        value = cast(raw)
    except ValueError:
        raise ValueError(f'Invalid value for {key}: {raw}')
    if not lo <= value <= hi:
        raise ValueError(f'{key.replace("_", " ").capitalize()} must be between {lo} and {hi}.')
    return value


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/documentation')
def documentation():
    path = os.path.join(APP_ROOT, 'DOCUMENTATION.md')
    if os.path.exists(path):
        return send_file(path, mimetype='text/markdown')
    return 'Documentation not found', 404


@app.route('/api/capabilities')
def capabilities():
    import slytherins
    return jsonify({'version': slytherins.__version__, 'examples': example_count()})


@app.route('/api/jobs', methods=['POST'])
def submit():
    form = request.form
    job_id = uuid.uuid4().hex[:12]
    path = os.path.join(JOBS_DIR, job_id)
    inputs = os.path.join(path, 'input')          # inputs are kept apart from the results
    os.makedirs(inputs)
    try:
        if form.get('input_mode') == 'example':
            if not example_count():
                raise ValueError('The example data is not installed.')
            sources = [EXAMPLE_DIR]
            label = f'example data ({example_count()} networks)'
            default_name = 'example'
        else:
            names = save_uploads(request.files.getlist('files'), inputs)
            sources = [inputs]
            label = names[0] if len(names) == 1 else f'{len(names)} files'
            default_name = None
        name = re.sub(r'[^\w.-]+', '_', form.get('name', '').strip())[:60] or default_name
        stats_args = ['--bootstrap', str(number(form, 'bootstrap', 2000, 100, 100000)),
                      '--block-length', str(number(form, 'block_length', 0, 0, 100000)),
                      '--seed', str(number(form, 'seed', 1, 0, 2 ** 31 - 1)),
                      '--min-changes', str(number(form, 'min_changes', 1.0, 0, 50, float))]
    except ValueError as exc:
        shutil.rmtree(path, ignore_errors=True)
        return jsonify({'error': str(exc)}), 400

    args = ['--outdir', path] + stats_args
    if name:
        args += ['--name', name]
    with open(os.path.join(path, 'job.json'), 'w') as fh:
        json.dump({'id': job_id, 'created': time.time(), 'input': label, 'args': args}, fh)

    if FROZEN:
        cmd = [sys.executable, '--run-slytherins'] + sources + args
    else:
        cmd = [sys.executable, os.path.join(APP_ROOT, 'slytherins.py')] + sources + args
    log = open(os.path.join(path, 'run.log'), 'w')
    env = dict(os.environ, PYTHONUNBUFFERED='1')
    PROCS[job_id] = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=path, env=env)
    log.close()
    return jsonify({'job': job_id})


@app.route('/api/jobs/<job_id>')
def job_status(job_id):
    path = job_dir(job_id)
    proc = PROCS.get(job_id)
    status_file = os.path.join(path, 'status.json')
    state, error = 'running', None
    if os.path.exists(status_file):
        with open(status_file) as fh:
            st = json.load(fh)
        state, error = st['state'], st.get('error')
    elif proc is None or proc.poll() is not None:
        if os.path.exists(os.path.join(path, 'cancelled')):
            state = 'cancelled'
        else:
            state, error = 'failed', 'The analysis stopped unexpectedly (see the log).'
    lines, prog, message = [], 0.0, ''
    log_path = os.path.join(path, 'run.log')
    if os.path.exists(log_path):
        with open(log_path, errors='replace') as fh:
            for line in fh:
                if line.startswith('@@progress'):
                    parts = line.split(maxsplit=2)
                    prog = float(parts[1])
                    message = parts[2].strip() if len(parts) > 2 else ''
                else:
                    lines.append(line.rstrip('\n'))
    out = {'state': state, 'error': error, 'progress': prog, 'message': message,
           'log': '\n'.join(lines[-400:])}
    if state == 'done':
        with open(os.path.join(path, 'summary.json')) as fh:
            out['summary'] = json.load(fh)
    return jsonify(out)


@app.route('/api/jobs/<job_id>/cancel', methods=['POST'])
def cancel(job_id):
    path = job_dir(job_id)
    proc = PROCS.get(job_id)
    if proc and proc.poll() is None:
        open(os.path.join(path, 'cancelled'), 'w').close()
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return jsonify({'state': 'cancelled'})


@app.route('/api/jobs/<job_id>/files/<path:filename>')
def job_file(job_id, filename):
    path = job_dir(job_id)
    return send_from_directory(path, filename, as_attachment=request.args.get('download') == '1')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--run-slytherins':
        import slytherins
        sys.exit(slytherins.main(sys.argv[2:]))
    purge_old_jobs()
    host = os.environ.get('SLYTHERINS_HOST', '127.0.0.1')
    port = int(os.environ.get('SLYTHERINS_PORT', '5070'))
    url = f'http://{"127.0.0.1" if host == "0.0.0.0" else host}:{port}/'
    print(f'SlytheRINs: open {url} in your browser (Ctrl+C to stop).')
    print(f'Jobs are stored in {JOBS_DIR}')
    if FROZEN or '--browser' in sys.argv:
        import threading
        import webbrowser
        threading.Timer(1.25, lambda: webbrowser.open_new(url)).start()
    # Debug mode stays off: Werkzeug's interactive debugger would let anyone who
    # reaches the port run code.
    app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == '__main__':
    main()
