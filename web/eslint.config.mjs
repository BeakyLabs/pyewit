import js from "@eslint/js";
import ts from "typescript-eslint";
import vue from "eslint-plugin-vue";
import sonarjs from "eslint-plugin-sonarjs";
import { defineConfig } from "eslint/config";
export default defineConfig(
  { ignores: [".nuxt-ui/**", "dist/**", "dist-*/**", "test-results/**"] },
  {
    files: ["**/*.mjs"],
    extends: [js.configs.recommended],
    languageOptions: {
      globals: { process: "readonly", console: "readonly", URL: "readonly" },
    },
  },
  { files: ["**/*.{ts,vue}"], extends: [ts.configs.recommended] },
  vue.configs["flat/essential"],
  {
    files: ["**/*.vue"],
    languageOptions: {
      parserOptions: { parser: ts.parser, extraFileExtensions: [".vue"] },
    },
  },
  sonarjs.configs.recommended,
);
