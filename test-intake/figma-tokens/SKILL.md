---
name: "figma-tokens"
description: "Extract design tokens from Figma files and sync to code. Use when syncing Figma variables to Tailwind or CSS."
source: "test"
risk: "low"
license: "MIT"
---
# Figma Design Tokens

## Steps

1. Open Figma file with variables
2. Export variables as JSON
3. Transform to W3C design token format
4. Generate CSS variables, Tailwind config, or Style Dictionary
5. Sync to repository

## Configuration

- Token types: color, spacing, typography, radius
- Output formats: CSS, SCSS, Tailwind, Style Dictionary
