import { randomBytes } from 'node:crypto';
import { Trx, TronWeb } from 'tronweb';

const MAX_INPUT_BYTES = 8192;

function createEphemeralTestIdentity() {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    const privateKey = randomBytes(32).toString('hex');
    try {
      const address = TronWeb.address.fromPrivateKey(privateKey);
      if (typeof address === 'string' && TronWeb.isAddress(address)) {
        return { privateKey, address };
      }
    } catch {
      // An out-of-range random scalar is discarded and regenerated.
    }
  }
  throw new Error('could not generate an ephemeral test identity');
}

function readStdin() {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    process.stdin.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_INPUT_BYTES) {
        reject(new Error('input too large'));
        process.stdin.destroy();
        return;
      }
      chunks.push(chunk);
    });
    process.stdin.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    process.stdin.on('error', reject);
  });
}

async function recover(message, signature) {
  if (typeof message !== 'string' || message.length < 1 || message.length > 1800) {
    throw new Error('invalid message');
  }
  if (typeof signature !== 'string' || !/^0x[0-9a-fA-F]{130}$/.test(signature)) {
    throw new Error('invalid signature');
  }
  const address = await Trx.verifyMessageV2(message, signature);
  if (typeof address !== 'string' || !TronWeb.isAddress(address)) {
    throw new Error('signature recovery returned an invalid TRON address');
  }
  return address;
}

async function selfTest() {
  const sender = createEphemeralTestIdentity();
  const receiver = createEphemeralTestIdentity();
  const message = 'MojProp verifier self-test — TIP-191 plaintext v2';
  const signature = await Trx.signMessageV2(message, sender.privateKey);
  const recovered = await recover(message, signature);
  if (recovered !== sender.address) throw new Error('recovered signer mismatch');
  const tampered = await recover(`${message}!`, signature);
  if (tampered === sender.address) throw new Error('tampered message unexpectedly recovered expected signer');
  process.stdout.write(JSON.stringify({ ok: true, api: 'Trx.verifyMessageV2', address_match: true, tamper_rejected_by_address_mismatch: true, message, signature, expected_address: sender.address, receiver_test_address: receiver.address }) + '\n');
}

try {
  if (process.argv.includes('--self-test')) {
    await selfTest();
  } else {
    const input = JSON.parse(await readStdin());
    const address = await recover(input.message, input.signature);
    process.stdout.write(JSON.stringify({ address }) + '\n');
  }
} catch (error) {
  process.stderr.write('TRON signature verification failed closed: ' + String(error?.message ?? 'unknown error') + '\n');
  process.exitCode = 2;
}
