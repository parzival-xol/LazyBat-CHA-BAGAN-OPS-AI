export function SidebarTrees() {
  const sizes = [
    { width: 30, height: 45 },
    { width: 40, height: 60 },
    { width: 26, height: 39 },
  ];

  return (
    <div className="flex items-end justify-center gap-1 opacity-80" aria-hidden="true">
      {sizes.map((size, i) => (
        <svg
          key={i}
          className="tree"
          viewBox="0 0 40 60"
          width={size.width}
          height={size.height}
        >
          <g className="tree-sway">
            <rect x="18" y="32" width="5" height="24" rx="2.5" fill="var(--mascot-trunk)" />
            <circle cx="20" cy="22" r="14" fill="var(--mascot-leaf-deep)" />
            <circle cx="12" cy="28" r="9" fill="var(--primary)" />
            <circle cx="29" cy="28" r="9" fill="var(--primary)" />
          </g>
        </svg>
      ))}
    </div>
  );
}
