// Copyright 2026 Pantalytics
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// A mail server that keeps what it gets and sends nothing on.
//   SMTP_HOST: where Odoo finds this machine, such as the gateway of its Docker network.
const net = require("net");
const HOST = process.env.SMTP_HOST || "127.0.0.1";

function decode(raw) {
    return raw
        .replace(/=\r?\n/g, "")
        .replace(/=([0-9A-F]{2})/g, (_, hex) => String.fromCharCode(parseInt(hex, 16)))
        .replace(/(?:^[A-Za-z0-9+/=]{60,}\r?\n)+^[A-Za-z0-9+/=]*\r?$/gm, (part) =>
            Buffer.from(part, "base64").toString("utf8")
        );
}

module.exports = async function smtp() {
    const mails = [];
    const server = net.createServer((socket) => {
        let buffer = "";
        let to = [];
        let data = false;
        const say = (line) => socket.write(`${line}\r\n`);
        say("220 e2e");
        socket.on("error", () => {});
        socket.on("data", (chunk) => {
            buffer += chunk.toString("latin1");
            for (;;) {
                const end = buffer.indexOf(data ? "\r\n.\r\n" : "\r\n");
                if (end < 0) {
                    return;
                }
                const text = buffer.slice(0, end);
                buffer = buffer.slice(end + (data ? 5 : 2));
                if (data) {
                    mails.push({to, text: decode(text)});
                    [to, data] = [[], false];
                    say("250 kept");
                } else if (/^DATA/i.test(text)) {
                    data = true;
                    say("354 go on");
                } else if (/^QUIT/i.test(text)) {
                    say("221 bye");
                    socket.end();
                } else {
                    /^RCPT/i.test(text) && to.push(text.replace(/^.*<|>.*$/g, ""));
                    say("250 ok");
                }
            }
        });
    });
    await new Promise((ready) => server.listen(0, HOST, ready));
    return {
        vals: {name: "e2e", smtp_host: HOST, smtp_port: server.address().port, sequence: 0},
        mails,
        close: () => server.close(),
    };
};
