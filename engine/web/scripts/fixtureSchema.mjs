import { execFileSync } from 'node:child_process';
import path from 'node:path';

// Give required columns defaults so fixtures can omit unrelated fields.
const sql = execFileSync('python3', ['-I', '-c',
  'import sys; sys.path.insert(0, sys.argv[1]); from engine.core.db import SCHEMA_SQL; print(SCHEMA_SQL)',
  path.resolve(import.meta.dirname, '../../..')], { encoding: 'utf8' });

export const schema = sql.replace(/ (TEXT|INTEGER|REAL) NOT NULL(?! DEFAULT)/g, (m, type) => `${m} DEFAULT ${type === 'TEXT' ? "'x'" : '0'}`);
