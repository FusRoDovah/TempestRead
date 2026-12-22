// Calls into Python. The address of the page contains the key that the server asks for.

export async function call(name, values = {}) {
  let reply;
  try {
    reply = await (await fetch(`api/${name}`, { method: 'POST', body: JSON.stringify(values) })).json();
  } catch {
    throw new Error('TempestRead does not answer. Please start it again.');
  }
  if (!reply.ok) throw new Error(reply.error);
  return reply.data;
}

export async function fileData(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = '';
  for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
  return btoa(text);
}
