import * as crypto from 'crypto';
import { AuditEvent } from '@resqanbeex/schemas';

export class AuditHashChain {
  static computeEventHash(previousHash: string, eventData: Record<string, unknown>): string {
    const canonicalString = JSON.stringify(eventData, Object.keys(eventData).sort());
    return crypto.createHash('sha256').update(previousHash + canonicalString).digest('hex');
  }
}

console.log('[Audit Lake Service] Cryptographic WORM engine initialized');
