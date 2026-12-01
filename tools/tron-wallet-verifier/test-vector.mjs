// Test-only ephemeral signer. Private keys are returned only to the local test
// process and are never logged, persisted, or used for funds.
import { randomBytes } from 'node:crypto';
import { Trx, TronWeb } from 'tronweb';

function createEphemeralTestIdentity() {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    const privateKey = randomBytes(32).toString('hex');
    try {
      const address = TronWeb.address.fromPrivateKey(privateKey);
      if (typeof address === 'string' && TronWeb.isAddress(address)) return { privateKey, address };
    } catch {
      // Discard an out-of-range random scalar.
    }
  }
  throw new Error('could not generate an ephemeral test identity');
}

if (process.argv.includes('--new-identity')) {
  const identity = createEphemeralTestIdentity();
  process.stdout.write(JSON.stringify({ address: identity.address, private_key: identity.privateKey }) + '\n');
} else {
  let raw = '';
  for await (const chunk of process.stdin) raw += chunk;
  if (Buffer.byteLength(raw, 'utf8') > 8192) throw new Error('test message too large');
  const input = JSON.parse(raw);
  if (typeof input.message !== 'string' || !input.message || input.message.length > 1800) throw new Error('invalid test message');
  if (typeof input.private_key !== 'string' || !/^[0-9a-fA-F]{64}$/.test(input.private_key)) throw new Error('invalid test-only private key');
  const address = TronWeb.address.fromPrivateKey(input.private_key);
  const signature = await Trx.signMessageV2(input.message, input.private_key);
  process.stdout.write(JSON.stringify({ signature, address }) + '\n');
}
