const { execSync } = require('child_process');

const PORTS = [5173, 8765];

function killPortWindows(port) {
  try {
    const output = execSync(`netstat -ano -p tcp`, {
      encoding: 'utf8',
      stdio: ['pipe', 'pipe', 'ignore'],
    });
    const lines = output.split('\n');
    const pids = new Set();

    for (const line of lines) {
      const parts = line.trim().split(/\s+/);
      if (parts.length >= 5 && parts[1]) {
        // Match e.g. 0.0.0.0:5173, 127.0.0.1:5173, [::]:5173
        const localAddr = parts[1];
        if (localAddr.endsWith(`:${port}`)) {
          const pid = parseInt(parts[parts.length - 1], 10);
          if (pid && pid !== process.pid && pid > 4) {
            pids.add(pid);
          }
        }
      }
    }

    for (const pid of pids) {
      try {
        console.log(`[clean-ports] Freeing port ${port} (killing PID ${pid})...`);
        execSync(`taskkill /F /T /PID ${pid}`, { stdio: 'ignore' });
      } catch {
        // Process might have already exited
      }
    }
  } catch {
    // netstat failure or no output
  }
}

function killPortUnix(port) {
  try {
    const output = execSync(`lsof -ti:${port}`, {
      encoding: 'utf8',
      stdio: ['pipe', 'pipe', 'ignore'],
    });
    const pids = output
      .trim()
      .split('\n')
      .map((p) => parseInt(p, 10))
      .filter((p) => p && p !== process.pid);

    for (const pid of pids) {
      try {
        console.log(`[clean-ports] Freeing port ${port} (killing PID ${pid})...`);
        process.kill(pid, 'SIGKILL');
      } catch {
        // Ignore
      }
    }
  } catch {
    // lsof exits with code 1 if no process found
  }
}

function main() {
  const isWindows = process.platform === 'win32';
  for (const port of PORTS) {
    if (isWindows) {
      killPortWindows(port);
    } else {
      killPortUnix(port);
    }
  }
}

main();

