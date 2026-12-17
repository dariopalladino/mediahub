// Minimal inline SVG icon set (stroke-based, 24px grid) so the UI has no
// icon-library dependency. Each takes className for sizing/color (currentColor).

import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement>;

function base(props: P) {
  return {
    xmlns: "http://www.w3.org/2000/svg",
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.75,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    width: 20,
    height: 20,
    "aria-hidden": true,
    ...props,
  };
}

export const IconGrid = (p: P) => (
  <svg {...base(p)}>
    <rect x="3" y="3" width="7" height="7" rx="1.5" />
    <rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" />
    <rect x="14" y="14" width="7" height="7" rx="1.5" />
  </svg>
);

export const IconFiles = (p: P) => (
  <svg {...base(p)}>
    <path d="M14 3v5h5" />
    <path d="M19 8v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h7z" />
    <path d="M9 13h6M9 17h4" />
  </svg>
);

export const IconActivity = (p: P) => (
  <svg {...base(p)}>
    <path d="M3 12h4l3 8 4-16 3 8h4" />
  </svg>
);

export const IconSearch = (p: P) => (
  <svg {...base(p)}>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.5-3.5" />
  </svg>
);

export const IconBell = (p: P) => (
  <svg {...base(p)}>
    <path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6" />
    <path d="M10.5 19a1.8 1.8 0 0 0 3 0" />
  </svg>
);

export const IconSun = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const IconMoon = (p: P) => (
  <svg {...base(p)}>
    <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
  </svg>
);

export const IconMenu = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 6h16M4 12h16M4 18h16" />
  </svg>
);

export const IconClose = (p: P) => (
  <svg {...base(p)}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);

export const IconChevronLeft = (p: P) => (
  <svg {...base(p)}>
    <path d="m15 6-6 6 6 6" />
  </svg>
);

export const IconChevronRight = (p: P) => (
  <svg {...base(p)}>
    <path d="m9 6 6 6-6 6" />
  </svg>
);

export const IconDownload = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 3v12m0 0 4-4m-4 4-4-4" />
    <path d="M5 21h14" />
  </svg>
);

export const IconExternal = (p: P) => (
  <svg {...base(p)}>
    <path d="M14 5h5v5" />
    <path d="M19 5l-8 8" />
    <path d="M19 14v4a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" />
  </svg>
);

export const IconImage = (p: P) => (
  <svg {...base(p)}>
    <rect x="3" y="4" width="18" height="16" rx="2" />
    <circle cx="9" cy="10" r="1.6" />
    <path d="m4 18 5-5 4 3 3-2 4 4" />
  </svg>
);

export const IconVideo = (p: P) => (
  <svg {...base(p)}>
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="m10 9 5 3-5 3z" />
  </svg>
);

export const IconAudio = (p: P) => (
  <svg {...base(p)}>
    <path d="M9 18V6l10-2v12" />
    <circle cx="6.5" cy="18" r="2.5" />
    <circle cx="16.5" cy="16" r="2.5" />
  </svg>
);

export const IconDoc = (p: P) => (
  <svg {...base(p)}>
    <path d="M14 3v5h5" />
    <path d="M19 8v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h7z" />
  </svg>
);

export const IconCloud = (p: P) => (
  <svg {...base(p)}>
    <path d="M7 18a4 4 0 0 1-.5-7.97A5.5 5.5 0 0 1 17 8.6a4.2 4.2 0 0 1 .5 9.4z" />
  </svg>
);

export const IconDrive = (p: P) => (
  <svg {...base(p)}>
    <rect x="3" y="13" width="18" height="7" rx="2" />
    <path d="M5 13 8 6h8l3 7" />
    <circle cx="17.5" cy="16.5" r=".8" fill="currentColor" stroke="none" />
  </svg>
);

export const IconCopy = (p: P) => (
  <svg {...base(p)}>
    <rect x="9" y="9" width="12" height="12" rx="2" />
    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
  </svg>
);

export const IconRefresh = (p: P) => (
  <svg {...base(p)}>
    <path d="M20 11a8 8 0 1 0-.5 4" />
    <path d="M20 5v6h-6" />
  </svg>
);

export const IconUser = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="8" r="4" />
    <path d="M4 20a8 8 0 0 1 16 0" />
  </svg>
);

export const IconLogo = (p: P) => (
  <svg {...base({ viewBox: "0 0 240 240", ...p })}>
    <defs>
      <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#1a1a2e"/>
        <stop offset="100%" stop-color="#16213e"/>
      </linearGradient>
      <linearGradient id="driveGrad" x1="0%" y1="0%" x2="100%" y2="0%">
        <stop offset="0%" stop-color="#4fc3f7"/>
        <stop offset="100%" stop-color="#29b6f6"/>
      </linearGradient>
      <linearGradient id="playGrad" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#ff6f00"/>
        <stop offset="100%" stop-color="#ffa040"/>
      </linearGradient>
      <linearGradient id="scanGrad" x1="0%" y1="0%" x2="100%" y2="0%">
        <stop offset="0%" stop-color="#4fc3f7" stop-opacity="0"/>
        <stop offset="50%" stop-color="#4fc3f7" stop-opacity="1"/>
        <stop offset="100%" stop-color="#4fc3f7" stop-opacity="0"/>
      </linearGradient>
      <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
        <feGaussianBlur stdDeviation="3" result="blur"/>
        <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
      </filter>
      <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%">
        <feDropShadow dx="0" dy="2" stdDeviation="4" flood-color="#000" flood-opacity="0.3"/>
      </filter>
    </defs>

    <g id="bg" filter="url(#shadow)">
      <polygon points="120,18 204,63 204,157 120,202 36,157 36,63"
              fill="url(#bgGrad)" stroke="#4fc3f7" stroke-width="1.5" stroke-opacity="0.4"/>
      <polygon points="120,28 196,68 196,152 120,192 44,152 44,68"
              fill="none" stroke="#4fc3f7" stroke-width="0.5" stroke-opacity="0.2"/>
    </g>

    <g id="drives">
      <rect className="drive-bar" x="68" y="72" width="104" height="10" rx="5" fill="url(#driveGrad)" opacity="0.6"/>
      <rect className="drive-bar" x="56" y="108" width="128" height="14" rx="7" fill="url(#driveGrad)" opacity="0.9"/>
      <rect className="drive-bar" x="68" y="152" width="104" height="10" rx="5" fill="url(#driveGrad)" opacity="0.6"/>
      <circle cx="74" cy="77" r="2.5" fill="#69f0ae"/>
      <circle cx="62" cy="115" r="3" fill="#69f0ae"/>
      <circle cx="74" cy="157" r="2.5" fill="#69f0ae"/>
    </g>

    <g id="play" filter="url(#glow)">
      <polygon points="108,104 132,115 108,126" fill="url(#playGrad)"/>
    </g>

    <g id="orbit">
      <circle className="node" cx="168" cy="52" r="7" fill="#ff6f00" opacity="0.9"/>
      <circle cx="168" cy="52" r="3" fill="#fff" opacity="0.7"/>
      <circle className="node" cx="72" cy="52" r="6" fill="#4fc3f7" opacity="0.9"/>
      <circle cx="72" cy="52" r="2.5" fill="#fff" opacity="0.7"/>
      <circle className="node" cx="168" cy="172" r="6" fill="#ab47bc" opacity="0.9"/>
      <circle cx="168" cy="172" r="2.5" fill="#fff" opacity="0.7"/>
      <circle className="node" cx="72" cy="172" r="5.5" fill="#69f0ae" opacity="0.9"/>
      <circle cx="72" cy="172" r="2.5" fill="#fff" opacity="0.7"/>
      <line x1="168" y1="59" x2="140" y2="72" stroke="#4fc3f7" stroke-width="0.8" opacity="0.3"/>
      <line x1="72" y1="59" x2="100" y2="72" stroke="#4fc3f7" stroke-width="0.8" opacity="0.3"/>
      <line x1="168" y1="165" x2="140" y2="158" stroke="#4fc3f7" stroke-width="0.8" opacity="0.3"/>
      <line x1="72" y1="165" x2="100" y2="158" stroke="#4fc3f7" stroke-width="0.8" opacity="0.3"/>
    </g>

    <g id="scan">
      <rect className="scan-line" x="56" y="113" width="128" height="2" rx="1" fill="url(#scanGrad)" opacity="0.8"/>
    </g>

    {/* <g id="text">
      <text x="120" y="228" text-anchor="middle"
            font-family="'Segoe UI', system-ui, -apple-system, sans-serif"
            font-size="16" font-weight="700" fill="#e0f7fa" letter-spacing="1">
        Media Hub
      </text>
    </g> */}
  </svg>  
  // <svg {...base(p)} strokeWidth={1.5}>
  //   <rect x="3" y="4" width="18" height="16" rx="3" />
  //   <path d="M9 4v16M15 4v16" />
  //   <path d="m9.8 10 3.4 2-3.4 2z" fill="currentColor" stroke="none" />
  // </svg>
);

export const IconScan = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 8V6a2 2 0 0 1 2-2h2M16 4h2a2 2 0 0 1 2 2v2M20 16v2a2 2 0 0 1-2 2h-2M8 20H6a2 2 0 0 1-2-2v-2" />
    <path d="M4 12h16" />
  </svg>
);

export const IconDedupe = (p: P) => (
  <svg {...base(p)}>
    <path d="M9 3H5a2 2 0 0 0-2 2v4" />
    <path d="M15 3h4a2 2 0 0 1 2 2v4" />
    <rect x="9" y="9" width="12" height="12" rx="2" />
    <path d="M9 15h6M12 12v6" />
  </svg>
);

export const IconPlay = (p: P) => (
  <svg {...base(p)}>
    <path d="M7 5v14l12-7z" />
  </svg>
);

export const IconKey = (p: P) => (
  <svg {...base(p)}>
    <circle cx="8" cy="15" r="4" />
    <path d="m10.8 12.2 8-8M17 5l3 3M14 8l2 2" />
  </svg>
);

export const IconSpinner = (p: P) => (
  <svg {...base(p)} className={`animate-spin ${p.className ?? ""}`}>
    <path d="M12 3a9 9 0 1 0 9 9" />
  </svg>
);

export const IconTrash = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 7h16" />
    <path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2" />
    <path d="M6 7l1 13a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-13" />
    <path d="M10 11v6M14 11v6" />
  </svg>
);

export const IconKnowledge = (p: P) => (
  <svg {...base(p)}>
    <circle cx="6" cy="6" r="2.5" />
    <circle cx="18" cy="7" r="2.5" />
    <circle cx="9" cy="18" r="2.5" />
    <path d="m8.5 6.2 7-.5M6.6 8.4l1.8 7.2M16.4 8.9l-5.8 7.2" />
  </svg>
);
