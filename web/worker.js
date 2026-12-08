/* Browser-only execution of the same Python engine used by convert.py. */
const modules = [
  "bit_writer.py", "maps.py", "browser.py", "level_dir.py",
  ...["__init__", "land_shape", "worms_bit", "worms_terrain_render", "worms_bridges",
    "worms_decor", "worms_spawn", "spawn_geometry", "theme_resources", "render_map"]
    .map(name => `map_converter/${name}.py`),
];

async function initialize(bundled) {
  const manifest = await fetch(bundled + "local.txt").catch(() => null);
  const indexURL = manifest?.ok && (await manifest.text()).trim() === "0.27.7"
    ? bundled : "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
  importScripts(indexURL + "pyodide.js");
  const pyodide = await loadPyodide({ indexURL });
  const sources = await Promise.all(modules.map(async name => {
    const response = await fetch(new URL(`core/${name}`, self.location.href));
    if (!response.ok) throw new Error(`The engine file ${name} could not be loaded.`);
    return [name, new Uint8Array(await response.arrayBuffer())];
  }));
  pyodide.FS.mkdirTree("/editor/map_converter");
  for (const [name, source] of sources) pyodide.FS.writeFile(`/editor/${name}`, source);
  await pyodide.loadPackage(["numpy", "pillow"]);
  return pyodide.runPython("import sys\nsys.path.insert(0, '/editor')\nfrom browser import process\nprocess");
}

let runtime;
self.onmessage = async ({ data: { id, request, runtimeURL } }) => {
  try {
    runtime ??= initialize(runtimeURL ?? new URL("runtime/", self.location.href).href).catch(error => {
      runtime = undefined;
      throw error;
    });
    const process = await runtime;
    self.postMessage({ id, ...JSON.parse(process(JSON.stringify(request))) });
  } catch (error) {
    self.postMessage({ id, error: error.message || String(error) });
  }
};
