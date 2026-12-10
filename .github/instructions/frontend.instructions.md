---
name: Frontend
description: Rules for changes under frontend/ (Next.js 14, TypeScript).
applyTo: "**/frontend/**"
---

# Frontend

- Next.js 14 App Router. Add `"use client"` only to interactive components.
- TypeScript is strict. Do not add `any` to silence the compiler.
- Ask Sam before you add a dependency.
- Before you finish, run:
  `cd frontend && npm run typecheck && npm run build`
