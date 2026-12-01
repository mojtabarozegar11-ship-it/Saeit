import { Trx } from "tronweb";

const fail = () => {
  process.stderr.write("signature verification failed\n");
  process.exit(1);
};

let raw = "";
for await (const chunk of process.stdin) {
  raw += chunk;
  if (raw.length > 8192) fail();
}

try {
  const input = JSON.parse(raw);
  if (
    input === null ||
    typeof input !== "object" ||
    typeof input.message !== "string" ||
    input.message.length < 1 ||
    input.message.length > 1800 ||
    typeof input.signature !== "string" ||
    !/^0x[a-fA-F0-9]{130}$/.test(input.signature)
  ) fail();

  // TronWeb 6.2.2 implements TIP-191 recovery locally; no RPC or private key.
  const address = Trx.verifyMessageV2(input.message, input.signature);
  if (typeof address !== "string" || !/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(address)) fail();
  process.stdout.write(JSON.stringify({ address }));
} catch {
  fail();
}
