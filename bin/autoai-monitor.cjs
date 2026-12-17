#!/usr/bin/env node
'use strict';

const { spawn, spawnSync } = require('node:child_process');
const path = require('node:path');

const windows = process.platform === 'win32';
const args = process.argv.slice(2);
const preferred = process.env.AUTOAI_MONITOR_PYTHON;
// Only Chat loads optional packages from the selected interpreter's site.
const isolated = ['-I', '-S', '-X', 'utf8'];
const flags = args.includes('--chat') ? ['-I', '-X', 'utf8'] : isolated;

function findPython() {
  // A configured interpreter is a single executable, including when its path
  // contains spaces. Never fall back silently to a different environment.
  const candidates = preferred ? [[preferred]] : windows
    ? [['py', '-3'], ['python'], ['python3']]
    : [['python3'], ['python'], ['py', '-3']];
  // Launch the interpreter directly so stopping this process also stops the
  // server, even when Windows used the intermediate py launcher to find it.
  const probe = 'import sys; print(sys.executable if sys.version_info >= (3, 11) else "")';
  for (const [command, ...prefix] of candidates) {
    const result = spawnSync(command, [...prefix, ...isolated, '-c', probe], {
      shell: false, windowsHide: true, timeout: 5000, encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    const executable = (result.stdout || '').trim();
    if (result.status === 0 && path.isAbsolute(executable)) return executable;
  }
  return null;
}

function launch(python) {
  const entry = path.resolve(__dirname, '..', 'run_monitor.py');
  const child = spawn(python, [...flags, entry, ...args], {
    shell: false, stdio: 'inherit', windowsHide: true,
  });

  const signals = { SIGINT: 130, SIGTERM: 143, SIGHUP: 129 };
  if (windows) signals.SIGBREAK = 130;
  let stopping, timer;
  const running = () => child.pid && child.exitCode === null && child.signalCode === null;
  const stopNow = () => { if (running()) child.kill('SIGKILL'); };
  for (const [signal, status] of Object.entries(signals)) {
    process.on(signal, () => {
      if (!running()) return;
      if (stopping) return stopNow();
      stopping = status;
      child.kill(windows ? 'SIGTERM' : signal);
      timer = setTimeout(stopNow, 2500).unref();
    });
  }
  process.once('exit', stopNow);
  child.once('error', error => {
    console.error('AutoAI Monitor could not run Python:', error.message);
    process.exitCode = 1;
  });
  child.once('close', (code, signal) => {
    clearTimeout(timer);
    process.exitCode = stopping ?? process.exitCode ?? code ?? signals[signal] ?? 1;
  });
}

const python = findPython();
if (python) {
  launch(python);
} else {
  console.error(preferred
    ? 'AUTOAI_MONITOR_PYTHON must point to a working Python 3.11+ executable, without arguments.'
    : 'AutoAI Monitor requires Python 3.11+. Install Python or set AUTOAI_MONITOR_PYTHON to the Python executable in your virtual environment.');
  process.exitCode = 1;
}
