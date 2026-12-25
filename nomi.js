(() => {
  const humor = document.querySelector('#humor');
  if (humor) {
    const update = () => {
      const value = Number(humor.value);
      document.querySelector('#humor-value').textContent = value;
      document.querySelector('#humor-reply').textContent = value < 34
        ? '欢迎回来。今天过得怎么样？'
        : value < 67 ? '回来啦！今天有什么好玩的事想讲给我听？'
        : '欢迎回来！我把耳朵竖了一整天，就等你讲个故事。';
    };
    humor.addEventListener('input', update);
    update();
  }
})();
