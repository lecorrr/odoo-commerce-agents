import type { ReactElement } from "react";

/**
 * The goods, drawn on a sheet of 160 by 120 that stands on the line at 104. The shop is invented, so
 * there are no photographs. `--t`, `--d` and `--l` are the colour of the variant, darker and lighter.
 */
const T = "var(--t)";
const D = "var(--d)";
const L = "var(--l)";
const INK = "var(--ink)";
const line = { fill: "none", strokeLinecap: "round", strokeLinejoin: "round" } as const;

const tent = (
  <>
    <path d="M30 104 6 104M130 104h24M54 52 12 104M106 52l42 52" stroke={D} {...line} />
    <path d="M22 104C34 62 56 34 80 34s46 28 58 70Z" fill={T} />
    <path d="M80 34c24 0 46 28 58 70H96C94 74 90 50 80 34Z" fill={D} />
    <path d="M62 104c2-26 8-44 18-54 10 10 16 28 18 54Z" fill={INK} />
    <path d="M62 104c2-26 8-44 18-54-4 18-6 36-6 54Z" fill={L} />
    <path d="M22 104C40 66 58 44 80 34" stroke={L} strokeWidth="1.5" {...line} />
  </>
);

const winterTent = (
  <>
    <path d="M18 104C28 58 54 30 80 30s52 28 62 74Z" fill={T} />
    <path d="M80 30c26 0 52 28 62 74h-38C102 70 94 46 80 30Z" fill={D} />
    <path d="M58 104c2-24 8-40 22-50 14 10 20 26 22 50Z" fill={INK} />
    <path
      d="M34 66C64 40 110 46 138 98M126 66C96 40 50 46 22 98"
      stroke={L}
      strokeWidth="2"
      {...line}
    />
    <path
      d="M8 104c4-8 10-10 16-8 4-6 12-6 16-1 6-4 12-2 14 4h52c2-6 8-8 14-4 4-5 12-5 16 1 6-2 12 0 16 8Z"
      fill="#fff"
    />
    <path
      d="M8 104c4-8 10-10 16-8 4-6 12-6 16-1 6-4 12-2 14 4M106 99c2-6 8-8 14-4 4-5 12-5 16 1 6-2 12 0 16 8"
      stroke="var(--line-dark)"
      {...line}
    />
  </>
);

const bigTent = (
  <>
    <path d="M12 104V74l28-32h80l28 32v30Z" fill={T} />
    <path d="M120 42l28 32v30h-34V62Z" fill={D} />
    <path d="M12 74l28-32h80l-12 20H36Z" fill={L} />
    <path d="M58 104V74q12-12 24 0v30Z" fill={INK} />
    <path d="M24 76h22v14H24ZM92 76h14v14H92Z" fill="#dfe9ea" />
    <path d="M35 76v14" stroke={T} strokeWidth="2" />
  </>
);

const sleepingBag = (
  <>
    <path
      d="M80 12c-24 0-31 20-29 40 2 21 9 40 13 52h32c4-12 11-31 13-52 2-20-5-40-29-40Z"
      fill={T}
    />
    <path
      d="M80 12c24 0 31 20 29 40-2 21-9 40-13 52H84c4-16 10-30 10-52 0-18-4-32-14-40Z"
      fill={D}
    />
    <ellipse cx="80" cy="33" rx="16" ry="15" fill={L} />
    <ellipse cx="80" cy="35" rx="10" ry="10" fill={INK} />
    <path
      d="M52 58q28 8 56 0M55 74q25 8 50 0M60 90q20 6 40 0"
      stroke={L}
      strokeWidth="1.5"
      {...line}
    />
  </>
);

const rolledMat = (
  <>
    <path d="M44 58h76a23 23 0 0 1 0 46H44Z" fill={T} />
    <path d="M44 90h95a23 23 0 0 1-19 14H44Z" fill={D} />
    <circle cx="44" cy="81" r="23" fill={L} />
    <path
      d="M44 81m-4 0a4 4 0 1 1 8 0a8 8 0 1 1-16 0a12 12 0 1 1 24 0a16 16 0 1 1-32 0"
      stroke={D}
      strokeWidth="2"
      {...line}
    />
    <path d="M78 58h7v46h-7ZM112 58h7v46h-7Z" fill={INK} />
  </>
);

const airMat = (
  <>
    <path d="M10 98 46 60q2-3 6-3h92q8 0 5 7l-16 34q-2 6-8 6H16q-10 0-6-6Z" fill={T} />
    <path d="M10 98q-4 6 6 6h109q6 0 8-6l16-34q2 8-2 14l-13 24q-3 6-10 6H16q-10-2-6-10Z" fill={D} />
    <path
      d="M30 98 62 62M50 98l30-36M70 98l26-36M90 98l22-36M110 98l18-36"
      stroke={L}
      strokeWidth="3"
      {...line}
    />
    <circle cx="22" cy="94" r="3" fill={INK} />
  </>
);

const bigPack = (
  <>
    <rect x="44" y="6" width="72" height="16" rx="8" fill={L} />
    <path d="M58 6v16M102 6v16" stroke={D} strokeWidth="3" />
    <path d="M48 40h64v54q0 10-10 10H58q-10 0-10-10Z" fill={T} />
    <path d="M40 62h10v32h-4q-6 0-6-6ZM110 62h10v26q0 6-6 6h-4Z" fill={D} />
    <path d="M46 44V32q0-8 10-8h48q10 0 10 8v12Z" fill={D} />
    <rect x="58" y="62" width="44" height="30" rx="5" fill={D} />
    <path d="M62 70h36" stroke={L} strokeWidth="2" {...line} />
    <path d="M62 40v18M98 40v18" stroke={INK} strokeWidth="4" />
  </>
);

const dayPack = (
  <>
    <path d="M70 30q0-10 10-10t10 10" stroke={D} strokeWidth="4" {...line} />
    <path d="M50 104q-4 0-4-6V56q0-28 34-28t34 28v42q0 6-4 6Z" fill={T} />
    <path d="M80 28q34 0 34 28v42q0 6-4 6H94V44q0-12-14-16Z" fill={D} />
    <path d="M56 104V80q0-8 8-8h32q8 0 8 8v24Z" fill={L} />
    <path d="M62 82h36M56 58q0-18 24-18t24 18" stroke={INK} strokeWidth="2" {...line} />
  </>
);

const flame = (
  <>
    <path d="M80 8c8 12 14 16 14 26a14 14 0 0 1-28 0C66 24 74 20 80 8Z" fill="#f0a63c" />
    <path d="M80 24c4 6 7 9 7 14a7 7 0 0 1-14 0c0-5 4-8 7-14Z" fill="#3f7fb0" />
  </>
);

const canister = (
  <>
    <path d="M50 78q0-10 12-10h36q12 0 12 10v20q0 6-6 6H56q-6 0-6-6Z" fill={T} />
    <path d="M98 68q12 0 12 10v20q0 6-6 6h-8V68Z" fill={D} />
    <path d="M50 82h60v10H50Z" fill={L} />
  </>
);

const burner = (
  <>
    {flame}
    <path
      d="M80 62 52 50M80 62l28-12M80 62V48M50 44v8M110 44v8"
      stroke="var(--steel)"
      strokeWidth="4"
      {...line}
    />
    <path d="M68 48h24l-4 6H72Z" fill="var(--steel-dark)" />
    <path d="M75 56h10v14H75Z" fill="var(--steel)" />
    <path d="M85 62h16" stroke="var(--steel-dark)" strokeWidth="3" {...line} />
    {canister}
  </>
);

const cookingSystem = (
  <>
    <path d="M54 18h52v44q0 4-4 4H58q-4 0-4-4Z" fill={T} />
    <path d="M92 18h14v44q0 4-4 4H92Z" fill={D} />
    <path d="M50 12h60v7H50Z" fill={INK} />
    <path d="M106 26h10q6 0 6 8v14q0 8-6 8h-10" stroke={D} strokeWidth="5" {...line} />
    <path d="M62 66h36l-6 10H68Z" fill="var(--steel)" />
    <path d="M74 76h12v6H74Z" fill="var(--steel-dark)" />
    <path d="M56 90q0-8 10-8h28q10 0 10 8v14H56Z" fill={L} />
    <path d="M62 30h22M62 38h14" stroke={L} strokeWidth="2" {...line} />
  </>
);

const gas = (
  <>
    <path d="M73 30h14v10H73Z" fill="var(--steel)" />
    <path d="M46 58q0-18 20-18h28q20 0 20 18v40q0 6-6 6H52q-6 0-6-6Z" fill={T} />
    <path d="M94 40q20 0 20 18v40q0 6-6 6H96V40Z" fill={D} />
    <path d="M46 62h68v24H46Z" fill={L} />
    <path d="M80 64c4 6 7 8 7 13a7 7 0 0 1-14 0c0-5 4-7 7-13Z" fill={T} />
  </>
);

const pots = (
  <>
    <path d="M52 28h56v10H52Z" fill="var(--steel-dark)" />
    <path d="M56 38h48v18H56Z" fill="var(--steel)" />
    <path d="M36 56h88v8H36Z" fill="var(--steel-dark)" />
    <path d="M42 64h76v30q0 10-10 10H52q-10 0-10-10Z" fill="var(--steel)" />
    <path d="M100 64h18v30q0 10-10 10H96q4-20 4-40Z" fill="var(--steel-dark)" />
    <path d="M118 72h26" stroke={T} strokeWidth="6" {...line} />
    <circle cx="80" cy="25" r="4" fill={T} />
  </>
);

const thermos = (
  <>
    <path d="M66 8h28v18H66Z" fill="var(--steel)" />
    <path d="M86 8h8v18h-8Z" fill="var(--steel-dark)" />
    <path d="M60 34q0-8 8-8h24q8 0 8 8v64q0 6-6 6H66q-6 0-6-6Z" fill={T} />
    <path d="M88 26h4q8 0 8 8v64q0 6-6 6h-6Z" fill={D} />
    <path d="M60 44h40v5H60ZM60 86h40v5H60Z" fill={L} />
    <path d="M69 58v20" stroke={L} strokeWidth="3" {...line} />
  </>
);

const filter = (
  <>
    <path
      d="M96 24q-4-10 10-10h14q12 0 12 14v64q0 12-12 12H98q-10 0-10-12V44q0-10 8-20Z"
      fill="#cfe3ec"
    />
    <path d="M88 60q22-8 44 0v32q0 12-12 12H98q-10 0-10-12Z" fill="#86b6cf" />
    <path d="M92 20C70 8 50 14 46 30" stroke={INK} strokeWidth="4" {...line} />
    <path d="M36 30h20v44H36Z" fill={T} />
    <path d="M49 30h7v44h-7Z" fill={D} />
    <path d="M40 74h12v8H40Z" fill={INK} />
    <path d="M46 88c4 5 6 7 6 10a6 6 0 0 1-12 0c0-3 2-5 6-10Z" fill="#5b98b8" />
  </>
);

const headlamp = (
  <>
    <path d="M80 84 24 120V44Z" fill="#f6dc8e" opacity="0" />
    <ellipse cx="80" cy="54" rx="50" ry="30" stroke={T} strokeWidth="11" fill="none" />
    <path d="M32 46a50 30 0 0 1 96 0" stroke={D} strokeWidth="11" {...line} strokeLinecap="butt" />
    <rect x="56" y="70" width="48" height="30" rx="8" fill={INK} />
    <circle cx="80" cy="85" r="11" fill="#f7e3a1" />
    <circle cx="80" cy="85" r="5" fill="#fffdf2" />
    <path d="M62 80v10M98 80v10" stroke={L} strokeWidth="3" {...line} />
  </>
);

const lantern = (
  <>
    <circle cx="80" cy="62" r="46" fill="#f7e3a1" opacity="0.55" />
    <path d="M60 34C60 10 100 10 100 34" stroke={INK} strokeWidth="4" {...line} />
    <path d="M60 32h40l6 10H54Z" fill={T} />
    <path d="M60 42h40v44H60Z" fill="#fdf3cf" />
    <path d="M76 50h8v30h-8Z" fill="#f0b94a" />
    <path d="M60 42h5v44h-5ZM95 42h5v44h-5Z" fill={D} />
    <path d="M52 86h56v12q0 6-6 6H58q-6 0-6-6Z" fill={T} />
    <path d="M92 86h16v12q0 6-6 6H92Z" fill={D} />
  </>
);

const powerBank = (
  <>
    <path d="M66 24V12h28" stroke={INK} strokeWidth="4" {...line} />
    <path d="M94 6h14v12H94Z" fill="var(--steel)" />
    <rect x="48" y="24" width="64" height="80" rx="9" fill={T} />
    <path d="M96 24h7q9 0 9 9v62q0 9-9 9h-7Z" fill={D} />
    <path d="M82 40 66 68h12l-4 22 18-30H80Z" fill={L} />
    <path d="M58 34h2M64 34h2M70 34h2" stroke={L} strokeWidth="4" {...line} />
  </>
);

const poles = (
  <>
    <path d="M44 14 104 102M116 14 56 102" stroke={T} strokeWidth="5" {...line} />
    <path d="M44 14l24 35M116 14 92 49" stroke={D} strokeWidth="7" {...line} />
    <path d="M40 8l10 15M120 8l-10 15" stroke={INK} strokeWidth="10" {...line} />
    <path d="M86 92l20-13M74 92 54 79" stroke={INK} strokeWidth="4" {...line} />
    <path d="M42 24q-14 10-6 22M118 24q14 10 6 22" stroke={INK} strokeWidth="2" {...line} />
  </>
);

const hammock = (
  <>
    <path d="M12 104V6M148 104V6" stroke="#8a6a4c" strokeWidth="9" />
    <path d="M16 34q64-26 128 0" stroke={INK} strokeWidth="1.5" {...line} />
    <path d="M28 40q52-22 104 0l-4 8q-48 60-96 0Z" fill="#fff" opacity="0.7" />
    <path
      d="M44 34l10 36M62 29l6 52M80 27v57M98 29l-6 52M116 34l-10 36M30 48h100M40 60h80"
      stroke="var(--line-dark)"
      {...line}
    />
    <path d="M16 40q14 4 20 8 44 36 88 0 6-4 20-8-20 54-64 54T16 40Z" fill={T} />
    <path d="M36 48q44 36 88 0-14 36-44 36T36 48Z" fill={D} />
  </>
);

const firstAid = (
  <>
    <path d="M64 38v-6q0-8 8-8h16q8 0 8 8v6" stroke={D} strokeWidth="5" {...line} />
    <rect x="32" y="38" width="96" height="66" rx="10" fill={T} />
    <path d="M108 38h10q10 0 10 10v46q0 10-10 10h-10Z" fill={D} />
    <path d="M72 50h16v13h13v16H88v13H72V79H59V63h13Z" fill="#fff" />
  </>
);

const poncho = (
  <>
    <path d="M80 10c-16 0-21 16-16 30L28 94q52 20 104 0L96 40c5-14 0-30-16-30Z" fill={T} />
    <path d="M80 10c16 0 21 16 16 30l36 54q-18 8-36 9L84 44c6-10 5-26-4-34Z" fill={D} />
    <path d="M80 18c-9 0-12 10-8 20 4 6 12 6 16 0 4-10 1-20-8-20Z" fill={INK} />
    <path d="M80 46v54" stroke={L} strokeWidth="2" {...line} />
    <path
      d="M20 26l-5 12M36 10l-5 12M138 18l-5 12M150 44l-5 12M18 62l-5 12"
      stroke="#7fb0c9"
      strokeWidth="3"
      {...line}
    />
  </>
);

const dryBag = (
  <>
    <path d="M52 34h56v60q0 10-10 10H62q-10 0-10-10Z" fill={T} />
    <path d="M92 34h16v60q0 10-10 10h-6Z" fill={D} />
    <rect x="44" y="20" width="72" height="13" rx="6" fill={D} />
    <path d="M44 26H34v12M116 26h10v12" stroke={INK} strokeWidth="4" {...line} />
    <path d="M62 50h26v34H62Z" fill={L} />
    <path d="M75 56c5 7 8 10 8 15a8 8 0 0 1-16 0c0-5 3-8 8-15Z" fill={T} />
  </>
);

const seatPad = (
  <>
    <path d="M30 92 52 60q3-4 8-4h72q8 0 5 8l-16 32q-3 8-10 8H34q-10 0-4-12Z" fill={T} />
    <path d="M28 98q2 4 8 4h75q7 0 10-6l16-32q2 6-1 12l-14 24q-3 6-10 6H34q-8-2-6-8Z" fill={D} />
    <path
      d="M58 68h12M78 68h12M98 68h12M48 80h12M68 80h12M88 80h12M40 92h12M60 92h12M80 92h12"
      stroke={L}
      strokeWidth="4"
      {...line}
    />
  </>
);

const sack = (
  <>
    <path d="M70 30q-8-14 10-16 18 2 10 16" stroke={D} strokeWidth="4" {...line} />
    <path
      d="M68 32h24c22 14 32 32 32 50 0 14-8 22-20 22H56c-12 0-20-8-20-22 0-18 10-36 32-50Z"
      fill={T}
    />
    <path d="M92 32c22 14 32 32 32 50 0 14-8 22-20 22H92c10-24 10-50 0-72Z" fill={D} />
    <path d="M64 34h32" stroke={INK} strokeWidth="5" {...line} />
  </>
);

export type Tint = "green" | "orange" | "red" | "blue" | "black" | "yellow";
type Shape = { readonly drawing: ReactElement; readonly tint: Tint };

/** The first name that fits decides, so the special ones stand before the general ones. */
const SHAPES: readonly (readonly [RegExp, Shape])[] = [
  [/намет.*зима/i, { drawing: winterTent, tint: "red" }],
  [/намет.*4/i, { drawing: bigTent, tint: "blue" }],
  [/намет/i, { drawing: tent, tint: "green" }],
  [/спальник.*−(10|5)/i, { drawing: sleepingBag, tint: "blue" }],
  [/спальник/i, { drawing: sleepingBag, tint: "orange" }],
  [/надувний килимок/i, { drawing: airMat, tint: "yellow" }],
  [/каремат|килим/i, { drawing: rolledMat, tint: "green" }],
  [/рюкзак.*25/i, { drawing: dayPack, tint: "green" }],
  [/рюкзак/i, { drawing: bigPack, tint: "black" }],
  [/пальник/i, { drawing: burner, tint: "red" }],
  [/приготування/i, { drawing: cookingSystem, tint: "orange" }],
  [/газ/i, { drawing: gas, tint: "blue" }],
  [/посуд/i, { drawing: pots, tint: "orange" }],
  [/термос/i, { drawing: thermos, tint: "green" }],
  [/фільтр/i, { drawing: filter, tint: "blue" }],
  [/налобний/i, { drawing: headlamp, tint: "orange" }],
  [/ліхтар/i, { drawing: lantern, tint: "green" }],
  [/павербанк/i, { drawing: powerBank, tint: "black" }],
  [/палиц/i, { drawing: poles, tint: "red" }],
  [/гамак/i, { drawing: hammock, tint: "orange" }],
  [/аптечк/i, { drawing: firstAid, tint: "red" }],
  [/пончо|дощовик/i, { drawing: poncho, tint: "green" }],
  [/гермомішок/i, { drawing: dryBag, tint: "yellow" }],
  [/сидушка/i, { drawing: seatPad, tint: "yellow" }],
];

const UNKNOWN: Shape = { drawing: sack, tint: "green" };

export function shapeOf(name: string): Shape {
  return SHAPES.find(([pattern]) => pattern.test(name))?.[1] ?? UNKNOWN;
}

const COLOURS: Record<string, Tint> = {
  зелений: "green",
  помаранчевий: "orange",
  червоний: "red",
  синій: "blue",
  чорний: "black",
  жовтий: "yellow",
};

export function tintOf(attributes: Record<string, string>): Tint | undefined {
  return COLOURS[attributes.Колір ?? ""];
}
