/**
 * 取扱説明書ページ。いま読んでいる章を目次で光らせるだけ。
 */
(function () {
  "use strict";

  var links = [].slice.call(document.querySelectorAll(".manual-toc a"));
  if (!links.length) return;
  var sections = links.map(function (a) { return document.getElementById(a.dataset.t); });

  function highlight() {
    var line = window.scrollY + 120;
    var current = 0;
    for (var i = 0; i < sections.length; i++) {
      if (sections[i] && sections[i].offsetTop <= line) current = i;
    }
    links.forEach(function (a, i) { a.classList.toggle("on", i === current); });
  }

  window.addEventListener("scroll", highlight, { passive: true });
  highlight();
})();
