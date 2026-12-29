export default {
  extends: "stylelint-config-standard",
  rules: { "import-notation": "string" },
  languageOptions: {
    syntax: {
      atRules: {
        theme: { prelude: "static" },
        utility: { prelude: "<custom-ident>" },
      },
    },
  },
};
