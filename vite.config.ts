import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { spawn } from 'node:child_process';
import type { IncomingMessage, ServerResponse } from 'node:http';
import { defineConfig, type Plugin } from 'vite';

const commands = process.env.PYTHON_CMD
  ? [process.env.PYTHON_CMD]
  : process.platform === 'win32'
    ? ['python', 'py']
    : ['python3'];

// 16 MiB uploads are base64 encoded. Leave room for options and JSON framing.
const maxBody = 24 * 1024 * 1024;

function handleRun(req: IncomingMessage, res: ServerResponse) {
  const stream = req.headers.accept === 'application/x-ndjson';
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('Content-Type', stream ? 'application/x-ndjson' : 'application/json');
  function fail(code: number, message: string) {
    if (res.destroyed || res.writableEnded) return;
    if (!res.headersSent) res.statusCode = code;
    res.end(JSON.stringify({ status: 'error', message }) + '\n');
  }
  if (req.method !== 'POST') return fail(405, 'POST required');
  const chunks: Buffer[] = [];
  let size = 0;
  req.on('data', (chunk: Buffer) => {
    size += chunk.length;
    if (size > maxBody) return fail(413, 'Request too large. Choose a smaller capture.');
    chunks.push(chunk);
  });
  req.on('end', () => {
    if (!res.writableEnded && !res.destroyed) start(Buffer.concat(chunks));
  });

  function start(body: Buffer, index = 0) {
    const child = spawn(commands[index], ['-m', 'rpkclust.api_runner'], {
      windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', RPK_STREAM: stream ? '1' : '0' },
    });
    let stdout = '';
    let stderr = '';
    let failed = false;
    const stop = () => {
      if (child.exitCode === null) child.kill();
    };
    res.once('close', stop);
    child.once('error', () => {
      failed = true;
      res.off('close', stop);
      if (res.destroyed) return;
      if (index + 1 < commands.length) start(body, index + 1);
      else fail(500, 'Could not start Python. Check PYTHON_CMD.');
    });
    child.stdin.on('error', () => {
      /* close reports the runner error */
    });
    child.stderr.setEncoding('utf8').on('data', (data) => {
      stderr += data;
    });
    if (stream) child.stdout.pipe(res, { end: false });
    else
      child.stdout.setEncoding('utf8').on('data', (data) => {
        stdout += data;
      });
    child.once('close', (code) => {
      res.off('close', stop);
      if (failed || res.destroyed) return;
      if (stream && res.headersSent) return res.end();
      try {
        const result = JSON.parse(stdout);
        if (stderr.trim()) result.stderr = stderr;
        res.statusCode = code !== 0 ? 500 : result.status === 'error' ? 400 : 200;
        res.end(JSON.stringify(result));
      } catch {
        fail(500, 'No valid response from Python. Check the backend installation.');
      }
    });
    child.stdin.end(body);
  }
}

function apiPlugin(): Plugin {
  return {
    name: 'rpkclust-api',
    configureServer(server) {
      server.middlewares.use('/api/run', handleRun);
    },
    configurePreviewServer(server) {
      server.middlewares.use('/api/run', handleRun);
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), apiPlugin()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, '.') } },
  server: {
    hmr: process.env.DISABLE_HMR !== 'true',
    watch: process.env.DISABLE_HMR === 'true' ? null : {},
  },
});
