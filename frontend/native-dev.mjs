import { createServer } from "vite";
import { existsSync } from "node:fs";

const [port, stopFile] = process.argv.slice(2);
const server = await createServer({
  server: { host: "127.0.0.1", port: Number(port), strictPort: true },
});
await server.listen();
server.printUrls();

const monitor = setInterval(async () => {
  if (existsSync(stopFile)) {
    clearInterval(monitor);
    await server.close();
  }
}, 250);
