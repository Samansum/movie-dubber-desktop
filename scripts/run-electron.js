const { spawn } = require('child_process');
const electron = require('electron');

const args = process.argv.slice(2);

const child = spawn(electron, args, {
  stdio: 'inherit',
  windowsHide: false,
});

child.on('close', (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
  } else {
    process.exit(code ?? 0);
  }
});

const forwardSignal = (signal) => {
  if (child && !child.killed) {
    try {
      child.kill(signal);
    } catch {
      // Ignore
    }
  }
};

process.on('SIGINT', () => forwardSignal('SIGINT'));
process.on('SIGTERM', () => forwardSignal('SIGTERM'));

