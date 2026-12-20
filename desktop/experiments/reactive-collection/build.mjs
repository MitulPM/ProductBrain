import { build } from 'vite';
import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const output=process.argv[2];
if (!output) throw new Error('Pass an isolated output directory.');
await build({configFile:false,define:{"process.env.NODE_ENV":JSON.stringify("production")},build:{outDir:output,emptyOutDir:false,
  lib:{entry:fileURLToPath(new URL('fixture.tsx',import.meta.url)),name:'CollectionTrial',formats:['iife'],
       fileName:()=> 'trial.js'}}});
await writeFile(join(output,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><title>Collection trial</title></head><body style="font:16px system-ui"><div id="root"></div><script src="trial.js"></script></body></html>');
