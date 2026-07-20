import express, { type Express } from "express";
import cors from "cors";
import pinoHttp from "pino-http";
import { createProxyMiddleware } from "http-proxy-middleware";
import router from "./routes";
import { logger } from "./lib/logger";

const app: Express = express();

app.use(
  pinoHttp({
    logger,
    serializers: {
      req(req) {
        return {
          id: req.id,
          method: req.method,
          url: req.url?.split("?")[0],
        };
      },
      res(res) {
        return {
          statusCode: res.statusCode,
        };
      },
    },
  }),
);
app.use(cors());
app.use(express.json());
app.use(express.urlencoded({ extended: true }));

// UPCDAS API routes
app.use("/api", router);

// Proxy everything else to the Django UPCDAS server on port 8000
const DJANGO_PORT = process.env["DJANGO_PORT"] ?? "8000";
app.use(
  "/",
  createProxyMiddleware({
    target: `http://127.0.0.1:${DJANGO_PORT}`,
    changeOrigin: true,
    ws: false,
    on: {
      error(err, _req, res) {
        logger.warn({ err }, "Django proxy error");
        if (res && "writeHead" in res) {
          (res as import("http").ServerResponse).writeHead(502, { "Content-Type": "text/plain" });
          (res as import("http").ServerResponse).end("UPCDAS server unavailable – start the Django workflow.");
        }
      },
    },
  }),
);

export default app;
