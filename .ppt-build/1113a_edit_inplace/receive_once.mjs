import http from "node:http";
import fs from "node:fs/promises";

const outputPath = process.argv[2];
const port = Number(process.argv[3] ?? 8765);

if (!outputPath) {
  throw new Error("Usage: node receive_once.mjs <output-path> [port]");
}

const server = http.createServer(async (request, response) => {
  if (request.method !== "POST" || request.url !== "/upload") {
    response.statusCode = 404;
    response.end("not found");
    return;
  }

  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  await fs.writeFile(outputPath, Buffer.concat(chunks));
  response.statusCode = 200;
  response.end("saved");
  server.close();
});

server.listen(port, "127.0.0.1", () => {
  console.log(`ready ${port}`);
});
