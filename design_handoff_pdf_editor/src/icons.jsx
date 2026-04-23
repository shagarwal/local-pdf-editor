/* Icon set — stroke-based, 1.5px, 16/20px viewboxes. */
const Icon = ({ d, size = 16, sw = 1.5, children, ...rest }) => (
  <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}
       fill="none" stroke="currentColor" strokeWidth={sw}
       strokeLinecap="round" strokeLinejoin="round" {...rest}>
    {d ? <path d={d} /> : children}
  </svg>
);

const IconExtract = (p) => (
  <Icon {...p}>
    <path d="M4 3h6l3 3v7a1 1 0 0 1-1 1H8" />
    <path d="M10 3v3h3" />
    <path d="M3 10h5M3 10l2-2M3 10l2 2" />
  </Icon>
);
const IconCombine = (p) => (
  <Icon {...p}>
    <rect x="2.5" y="3" width="7" height="9" rx="1" />
    <rect x="6.5" y="5" width="7" height="9" rx="1" />
  </Icon>
);
const IconCustom = (p) => (
  <Icon {...p}>
    <rect x="2.5" y="2.5" width="4.5" height="5.5" rx="0.5" />
    <rect x="9" y="2.5" width="4.5" height="5.5" rx="0.5" />
    <rect x="2.5" y="9" width="4.5" height="4.5" rx="0.5" />
    <rect x="9" y="9" width="4.5" height="4.5" rx="0.5" />
  </Icon>
);
const IconConvert = (p) => (
  <Icon {...p}>
    <path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z" />
    <path d="M9 2.5V6h3" />
    <path d="M6 11l2-2 2 2M8 9v3" />
  </Icon>
);
const IconFile = (p) => (
  <Icon {...p}>
    <path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z" />
    <path d="M9 2.5V6h3" />
  </Icon>
);
const IconFolder = (p) => (
  <Icon {...p}>
    <path d="M2 4.5a1 1 0 0 1 1-1h3l1.5 1.5H13a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4.5z" />
  </Icon>
);
const IconUpload = (p) => (
  <Icon {...p}>
    <path d="M8 10V3M8 3L5 6M8 3l3 3" />
    <path d="M3 10v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2" />
  </Icon>
);
const IconPlus = (p) => <Icon {...p} d="M8 3.5v9M3.5 8h9" />;
const IconX = (p) => <Icon {...p} d="M4 4l8 8M12 4l-8 8" />;
const IconTrash = (p) => (
  <Icon {...p}>
    <path d="M2.5 4h11M6 4V2.5h4V4M4 4l0.5 9a1 1 0 0 0 1 1h5a1 1 0 0 0 1-1L12 4" />
    <path d="M7 7v4M9 7v4" />
  </Icon>
);
const IconRotate = (p) => (
  <Icon {...p}>
    <path d="M13 8a5 5 0 1 1-1.5-3.5" />
    <path d="M13 2.5V5h-2.5" />
  </Icon>
);
const IconDuplicate = (p) => (
  <Icon {...p}>
    <rect x="5" y="5" width="8" height="8" rx="1" />
    <path d="M3 10V4a1 1 0 0 1 1-1h6" />
  </Icon>
);
const IconArrowUp = (p) => <Icon {...p} d="M8 12.5V3.5M8 3.5l-3 3M8 3.5l3 3" />;
const IconArrowDown = (p) => <Icon {...p} d="M8 3.5v9M8 12.5l-3-3M8 12.5l3-3" />;
const IconChevronDown = (p) => <Icon {...p} d="M4 6l4 4 4-4" />;
const IconCheck = (p) => <Icon {...p} d="M3 8l3 3 7-7" />;
const IconSearch = (p) => (
  <Icon {...p}>
    <circle cx="7" cy="7" r="4" />
    <path d="M10 10l3 3" />
  </Icon>
);
const IconSettings = (p) => (
  <Icon {...p}>
    <circle cx="8" cy="8" r="2" />
    <path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M3.2 12.8l1.4-1.4M11.4 4.6l1.4-1.4" />
  </Icon>
);
const IconDrag = (p) => (
  <Icon {...p}>
    <circle cx="6" cy="4" r="0.8" fill="currentColor" />
    <circle cx="10" cy="4" r="0.8" fill="currentColor" />
    <circle cx="6" cy="8" r="0.8" fill="currentColor" />
    <circle cx="10" cy="8" r="0.8" fill="currentColor" />
    <circle cx="6" cy="12" r="0.8" fill="currentColor" />
    <circle cx="10" cy="12" r="0.8" fill="currentColor" />
  </Icon>
);
const IconImage = (p) => (
  <Icon {...p}>
    <rect x="2.5" y="2.5" width="11" height="11" rx="1" />
    <circle cx="6" cy="6" r="1" />
    <path d="M13.5 10L10 7l-5.5 5.5" />
  </Icon>
);
const IconWord = (p) => (
  <Icon {...p}>
    <path d="M3 2.5h6l3 3v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.5z" />
    <path d="M9 2.5V6h3" />
    <path d="M5 9l1 3.5L7.5 10 9 12.5 10 9" strokeWidth="1" />
  </Icon>
);
const IconGrid = (p) => (
  <Icon {...p}>
    <rect x="2.5" y="2.5" width="4" height="4" rx="0.5" />
    <rect x="9.5" y="2.5" width="4" height="4" rx="0.5" />
    <rect x="2.5" y="9.5" width="4" height="4" rx="0.5" />
    <rect x="9.5" y="9.5" width="4" height="4" rx="0.5" />
  </Icon>
);
const IconKbd = (p) => (
  <Icon {...p}>
    <rect x="1.5" y="4" width="13" height="8" rx="1.5" />
    <path d="M4 7h.01M7 7h.01M10 7h.01M12 7h.01M4.5 10h7" />
  </Icon>
);
const IconSpark = (p) => (
  <Icon {...p}>
    <path d="M8 2v3M8 11v3M2 8h3M11 8h3M4 4l2 2M10 10l2 2M4 12l2-2M10 6l2-2" />
  </Icon>
);

Object.assign(window, {
  Icon, IconExtract, IconCombine, IconCustom, IconConvert,
  IconFile, IconFolder, IconUpload, IconPlus, IconX, IconTrash,
  IconRotate, IconDuplicate, IconArrowUp, IconArrowDown,
  IconChevronDown, IconCheck, IconSearch, IconSettings, IconDrag,
  IconImage, IconWord, IconGrid, IconKbd, IconSpark,
});
