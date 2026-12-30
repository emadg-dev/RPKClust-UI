// Dedicated worker. Only load the interpreter and the bundled examples over the network.
importScripts('/python/pyodide.js');

async function initialize() {
  const [py, bundle] = await Promise.all([
    loadPyodide({ indexURL: '/python/', packages: ['numpy'] }),
    fetch('/rpkclust.zip').then((r) => {
      if (!r.ok) throw Error('Could not load RPKClust. Reload the page to retry.');
      return r.arrayBuffer();
    }),
  ]);
  py.unpackArchive(bundle, 'zip');
  const run = py.runPython(`
import json, os
from rpkclust.api_runner import process_request
os.environ["RPK_STREAM"] = "1"

def analyze_request(raw):
    return json.dumps(process_request(json.loads(raw)), allow_nan=False)

analyze_request
`);
  py.setStdout({ batched: (line) => postMessage(JSON.parse(line)) });
  return run;
}

const ready = initialize();
self.onmessage = async ({ data }) => {
  try {
    const run = await ready;
    postMessage(JSON.parse(run(data)));
  } catch (error) {
    postMessage({ status: 'error', message: error.message || 'Browser analysis failed.' });
  }
};
