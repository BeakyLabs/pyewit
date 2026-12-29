import { createApp } from "vue";
import ui from "@nuxt/ui/vue-plugin";
import Root from "./AppRoot.vue";
import { applyPreferences } from "./composables/preferences";
applyPreferences();
createApp(Root).use(ui).mount("#app");
document.documentElement.hidden = false;
