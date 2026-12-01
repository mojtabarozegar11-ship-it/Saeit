// Test-only deterministic signing key. This key is public by design and MUST NOT be used for funds.
import { Trx, TronWeb } from 'tronweb';
const TEST_ONLY_PRIVATE_KEY = '0000000000000000000000000000000000000000000000000000000000000001';
let raw = '';
for await (const chunk of process.stdin) raw += chunk;
if (Buffer.byteLength(raw, 'utf8') > 8192) throw new Error('test message too large');
const input = JSON.parse(raw);
if (typeof input.message !== 'string' || !input.message || input.message.length > 1800) throw new Error('invalid test message');
const signature = await Trx.signMessageV2(input.message, TEST_ONLY_PRIVATE_KEY);
const address = TronWeb.address.fromPrivateKey(TEST_ONLY_PRIVATE_KEY);
process.stdout.write(JSON.stringify({ signature, address }) + '\n');
