<script lang="ts">
  import type { PerspectiveMeta, StoryItem, UILang } from "../lib/types";
  import StoryCard from "./StoryCard.svelte";

  interface Props {
    story: StoryItem;
    perspectivesMeta: Record<string, PerspectiveMeta>;
    lang: UILang;
  }

  let { story, perspectivesMeta, lang }: Props = $props();
</script>

<section class="hero-wrap" aria-label={lang === "bn" ? "শীর্ষ শিরোনাম" : "Lead story"}>
  <StoryCard {story} {perspectivesMeta} {lang} variant="hero" />
</section>

<style>
  .hero-wrap {
    margin-bottom: 4px;
  }
</style>
