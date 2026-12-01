import { Trx, TronWeb } from 'tronweb';

const MAX_INPUT_BYTES = 8192;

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
  // Public, deterministic test-only key. Never use a production wallet secret here.
  const testOnlyPrivateKey = '0000000000000000000000000000000000000000000000000000000000000001';
  const message = 'MojProp verifier self-test — TIP-191 plaintext v2';
  const expected = TronWeb.address.fromPrivateKey(testOnlyPrivateKey);
  const signature = await Trx.signMessageV2(message, testOnlyPrivateKey);
  const recovered = await recover(message, signature);
  if (recovered !== expected) throw new Error('recovered signer mismatch');
  const tampered = await recover(`${message}!`, signature);
  if (tampered === expected) throw new Error('tampered message unexpectedly recovered expected signer');
  const receiverTestAddress = TronWeb.address.fromPrivateKey('0000000000000000000000000000000000000000000000000000000000000002');
  process.stdout.write(JSON.stringify({ ok: true, api: 'Trx.verifyMessageV2', address_match: true, tamper_rejected_by_address_mismatch: true, message, signature, expected_address: expected, receiver_test_address: receiverTestAddress }) + '\n');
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
