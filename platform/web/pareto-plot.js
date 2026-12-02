function createParetoPlot(svg, reset, onSelect) {
  const initial = { yaw: -.62, pitch: .47, zoom: 1 };
  const axisColors = ['#265987', '#087568', '#934b23'];
  let view = { ...initial };
  let points = [], labels = [], ranges = [];
  let emptyMessage, gesture, suppressClick = false;

  function element(tag, attributes, content) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    if (content !== undefined) node.textContent = content;
    return node;
  }

  function draw() {
    const width = svg.clientWidth;
    const height = svg.clientHeight;
    if (!width || !height) return;
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    const frame = document.createDocumentFragment();
    const line = (a, b, color, opacity = 1) => frame.append(element('line', {
      x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: color, opacity
    }));
    if (!points.length) {
      frame.append(element('text', { x: width / 2, y: height / 2, 'text-anchor': 'middle',
        fill: '#55717c' }, emptyMessage));
      svg.replaceChildren(frame);
      return;
    }
    const scale = Math.min(width * .57, height * .51) * view.zoom;
    const cosYaw = Math.cos(view.yaw), sinYaw = Math.sin(view.yaw);
    const cosPitch = Math.cos(view.pitch), sinPitch = Math.sin(view.pitch);
    function project([x, y, z]) {
      const u = x - .5, v = y - .5, w = z - .5;
      const across = u * cosYaw - v * sinYaw;
      const back = -u * sinYaw - v * cosYaw;
      return { x: width / 2 + scale * across,
        y: height / 2 + scale * (back * sinPitch - w * cosPitch),
        depth: back * cosPitch + w * sinPitch };
    }
    const origin = project([0, 0, 0]);
    for (let i = 0; i <= 4; i++) {
      line(project([i / 4, 0, 0]), project([i / 4, 1, 0]), '#cbdbe0');
      line(project([0, i / 4, 0]), project([1, i / 4, 0]), '#cbdbe0');
    }
    const axisTitles = [];
    ranges.forEach(({ min, max }, axis) => {
      const onAxis = t => project([0, 0, 0].map((_, i) => i === axis ? t : 0));
      const end = onAxis(1);
      const color = axisColors[axis];
      line(origin, end, color);
      const dx = end.x - origin.x, dy = end.y - origin.y;
      const length = Math.hypot(dx, dy) || 1;
      const labelX = Math.max(36, Math.min(width - 36, end.x + 27 * dx / length));
      const labelY = Math.max(15, Math.min(height - 8, end.y + 16 * dy / length));
      axisTitles.push(element('text', { x: labelX, y: labelY, fill: color,
        'text-anchor': 'middle', 'font-size': 13, 'font-weight': 600,
        class: 'pareto-axis-title' }, labels[axis]));
      const format = value => String(Number(value.toPrecision(8)));
      const span = max - min;
      const ticks = span === 0 ? [.5] : [.18, .68];
      for (const t of ticks) {
        const at = onAxis(t);
        line({ x: at.x - 3, y: at.y }, { x: at.x + 3, y: at.y }, color);
        frame.append(element('text', { x: at.x, y: at.y + 15, fill: color,
          'text-anchor': 'middle', 'font-size': 10, class: 'pareto-tick' }, format(min + span * t)));
      }
    });
    const projected = points.map(({ solution, coords }) => ({ solution, ...project(coords) }));
    projected.sort((a, b) => a.depth - b.depth);
    for (const { solution, x, y } of projected) {
      const description = solution.id + ' · ' + solution.objectives.map((value, axis) =>
        `${labels[axis]} ${value}`).join('，');
      const dot = element('circle', { cx: x, cy: y, r: 5, class: 'pareto-point',
        tabindex: 0, role: 'button', 'aria-label': description });
      if (solution.color) dot.style.fill = solution.color;
      dot.append(element('title', {}, description));
      dot.onclick = () => onSelect(solution);
      dot.onkeydown = event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(solution);
        }
      };
      frame.append(dot);
    }
    frame.append(...axisTitles);
    svg.replaceChildren(frame);
  }

  function rotate(dx, dy) {
    view.yaw = (view.yaw + dx) % (2 * Math.PI);
    view.pitch = Math.min(1.35, Math.max(-1.35, view.pitch + dy));
    draw();
  }

  svg.addEventListener('pointerdown', event => {
    if (!points.length || !event.isPrimary || event.button !== 0) return;
    suppressClick = false;
    gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, dragging: false };
  });
  svg.addEventListener('pointermove', event => {
    if (!gesture || gesture.id !== event.pointerId || !event.buttons) return;
    const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
    if (!gesture.dragging && Math.hypot(dx, dy) < 4) return;
    if (!gesture.dragging) {
      gesture.dragging = true;
      suppressClick = true;
      svg.focus({ preventScroll: true });
      svg.setPointerCapture(event.pointerId);
      svg.classList.add('dragging');
    }
    gesture.x = event.clientX;
    gesture.y = event.clientY;
    rotate(dx * .012, dy * .012);
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture', 'pointerleave']) {
    svg.addEventListener(type, event => {
      if (gesture?.id !== event.pointerId) return;
      if (type === 'pointerleave' && svg.hasPointerCapture(event.pointerId)) return;
      gesture = null;
      svg.classList.remove('dragging');
    });
  }
  svg.addEventListener('click', event => {
    if (suppressClick && event.detail) event.stopPropagation();
    suppressClick = false;
  }, true);
  svg.addEventListener('wheel', event => {
    if (!points.length || event.ctrlKey) return;
    event.preventDefault();
    view.zoom = Math.max(.65, Math.min(1.25, view.zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1)));
    draw();
  }, { passive: false });
  const directions = { ArrowLeft: [-.12, 0], ArrowRight: [.12, 0],
    ArrowUp: [0, -.12], ArrowDown: [0, .12] };
  svg.addEventListener('keydown', event => {
    if (event.target !== svg || !points.length || !Object.hasOwn(directions, event.key)) return;
    event.preventDefault();
    rotate(...directions[event.key]);
  });
  reset.onclick = () => {
    view = { ...initial };
    draw();
  };
  new ResizeObserver(draw).observe(svg);
  return {
    setData(solutions, axisLabels, message = '没有可行解，无法选择方案', domain = solutions) {
      labels = axisLabels;
      emptyMessage = message;
      ranges = labels.map((_, axis) => domain.reduce(({ min, max }, solution) => {
        const value = solution.objectives[axis];
        return { min: Math.min(min, value), max: Math.max(max, value) };
      }, { min: Infinity, max: -Infinity }));
      points = solutions.map(solution => ({ solution, coords: ranges.map(({ min, max }, axis) =>
        min === max ? .5 : (solution.objectives[axis] - min) / (max - min)) }));
      reset.disabled = !points.length;
      view = { ...initial };
      draw();
    }
  };
}
