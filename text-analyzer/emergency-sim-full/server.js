import express from "express";
import http from "http";
import { Server } from "socket.io";
import cors from "cors";

const app = express();
const server = http.createServer(app);
const io = new Server(server, {
  cors: { origin: "*" }
});

app.use(cors());
app.use(express.json());

app.get("/", (req, res) => {
  res.send("Backend running...");
});

io.on("connection", (socket) => {
  console.log("Client connected:", socket.id);

  socket.on("incident", (data) => {
    console.log("Incident received:", data);
    io.emit("incident", data); // broadcast to all clients
  });
});

server.listen(4000, () => {
  console.log("✅ Server running at http://localhost:4000");
});
