import { AskButton } from "@/chat/AskButton";
import styles from "@/shop/horizon.module.css";
import type { Sky } from "@/shop/sky";

/** The name of the shop means the line where the sky meets the hills. The sky keeps the real time. */
export function Horizon({ sky }: { sky: Sky }) {
  return (
    <section className={styles.horizon} data-sky={sky}>
      <Hills />
      <div className={styles.words}>
        <h1>Зберемо вас у гори</h1>
        <p>
          Не знаєте, що взяти? Помічник підбере спорядження під ваш похід, порахує доставку й
          оформить замовлення просто в чаті.
        </p>
        <p className={styles.actions}>
          <AskButton className="button">Запитати помічника</AskButton>
          <a href="#catalogue" className="button quiet">
            До каталогу
          </a>
        </p>
      </div>
    </section>
  );
}

/** Drawn wider than its sheet, so that the hills reach the edges of any screen at one size. */
function Hills() {
  return (
    <svg className={styles.hills} viewBox="0 0 1440 320" aria-hidden="true">
      <defs>
        <path id="fir" d="M0-62 9-41H4L14-22H7L20 4H-20L-7-22H-14L-4-41H-9Z" />
      </defs>
      <g className={styles.stars}>
        <circle cx="-760" cy="-150" r="1.4" />
        <circle cx="-560" cy="-40" r="1.8" />
        <circle cx="-330" cy="-230" r="1.3" />
        <circle cx="-120" cy="-90" r="1.7" />
        <circle cx="60" cy="-262" r="1.3" />
        <circle cx="330" cy="-285" r="1.6" />
        <circle cx="560" cy="-180" r="1.2" />
        <circle cx="640" cy="-20" r="1.7" />
        <circle cx="700" cy="-250" r="1.8" />
        <circle cx="800" cy="-110" r="1.3" />
        <circle cx="880" cy="20" r="1.2" />
        <circle cx="930" cy="-215" r="1.5" />
        <circle cx="1040" cy="-60" r="1.8" />
        <circle cx="1230" cy="-260" r="1.3" />
        <circle cx="1290" cy="-30" r="1.4" />
        <circle cx="1370" cy="-150" r="1.8" />
        <circle cx="1520" cy="-70" r="1.4" />
        <circle cx="1660" cy="-240" r="1.7" />
        <circle cx="1830" cy="-120" r="1.3" />
        <circle cx="2050" cy="-190" r="1.6" />
        <circle cx="2240" cy="-30" r="1.4" />
      </g>
      <circle className={styles.light} cx="1150" cy="92" r="42" />
      <path
        className={styles.far}
        d="M-1000 137C-943 151 -885 174 -828 177C-771 180 -713 165 -656 159C-599 153 -541 157 -484 154C-427 151 -369 135 -312 125C-255 115 -197 120 -140 137C-83 153 -25 169 32 169C89 169 147 161 204 162C261 163 319 170 376 163C433 155 491 131 548 122C605 113 663 125 720 136C777 147 835 143 892 120C949 97 1007 81 1064 105C1121 130 1179 164 1236 160C1293 156 1351 130 1408 124C1465 118 1523 131 1580 139C1637 147 1695 145 1752 146C1809 147 1867 160 1924 172C1981 183 2039 183 2096 168C2153 153 2211 133 2268 131C2325 128 2383 138 2440 138V322H-1000Z"
      />
      <path
        className={styles.middle}
        d="M-1000 216C-943 213 -885 211 -828 202C-771 193 -713 179 -656 179C-599 178 -541 192 -484 207C-427 222 -369 233 -312 234C-255 235 -197 229 -140 229C-83 228 -25 232 32 228C89 224 147 209 204 195C261 181 319 174 376 180C433 186 491 202 548 211C605 219 663 219 720 221C777 223 835 231 892 237C949 243 1007 243 1064 231C1121 219 1179 198 1236 189C1293 180 1351 184 1408 190C1465 197 1523 201 1580 203C1637 204 1695 206 1752 216C1809 227 1867 243 1924 246C1981 249 2039 238 2096 224C2153 210 2211 198 2268 195C2325 193 2383 197 2440 195V322H-1000Z"
      />
      <path
        className={styles.near}
        d="M-1000 283C-943 282 -885 273 -828 265C-771 256 -713 250 -656 249C-599 248 -541 249 -484 246C-427 243 -369 236 -312 234C-255 231 -197 234 -140 243C-83 252 -25 264 32 270C89 276 147 274 204 272C261 269 319 268 376 270C433 271 491 273 548 269C605 264 663 252 720 243C777 234 835 229 892 232C949 235 1007 243 1064 247C1121 251 1179 251 1236 252C1293 252 1351 257 1408 265C1465 272 1523 282 1580 283C1637 284 1695 277 1752 268C1809 259 1867 252 1924 250C1981 247 2039 249 2096 247C2153 245 2211 238 2268 235C2325 231 2383 232 2440 240V322H-1000Z"
      />
      <g className={styles.ground}>
        <use href="#fir" transform="translate(-880 292) scale(0.9)" />
        <use href="#fir" transform="translate(-700 298) scale(1.2)" />
        <use href="#fir" transform="translate(-640 302) scale(0.8)" />
        <use href="#fir" transform="translate(-420 307) scale(1.1)" />
        <use href="#fir" transform="translate(-250 300) scale(0.8)" />
        <use href="#fir" transform="translate(-150 296) scale(1.2)" />
        <use href="#fir" transform="translate(-70 295) scale(0.9)" />
        <use href="#fir" transform="translate(26 294) scale(1.25)" />
        <use href="#fir" transform="translate(74 294) scale(0.85)" />
        <use href="#fir" transform="translate(130 293) scale(1.05)" />
        <use href="#fir" transform="translate(250 288) scale(1.35)" />
        <use href="#fir" transform="translate(296 286) scale(0.9)" />
        <use href="#fir" transform="translate(1262 304) scale(1.2)" />
        <use href="#fir" transform="translate(1306 304) scale(0.8)" />
        <use href="#fir" transform="translate(1372 301) scale(1.4)" />
        <use href="#fir" transform="translate(1424 299) scale(0.95)" />
        <use href="#fir" transform="translate(1560 290) scale(1.2)" />
        <use href="#fir" transform="translate(1690 285) scale(0.9)" />
        <use href="#fir" transform="translate(1760 286) scale(1.3)" />
        <use href="#fir" transform="translate(1960 292) scale(0.9)" />
        <use href="#fir" transform="translate(2100 293) scale(1.2)" />
        <use href="#fir" transform="translate(2290 297) scale(1)" />
        <path d="M-1000 289C-943 289 -885 289 -828 291C-771 292 -713 295 -656 299C-599 302 -541 305 -484 306C-427 306 -369 304 -312 301C-255 298 -197 295 -140 294C-83 293 -25 293 32 292C89 292 147 290 204 288C261 286 319 283 376 283C433 282 491 285 548 288C605 291 663 296 720 298C777 301 835 301 892 301C949 300 1007 300 1064 300C1121 301 1179 302 1236 302C1293 302 1351 301 1408 297C1465 294 1523 290 1580 287C1637 284 1695 283 1752 284C1809 285 1867 287 1924 289C1981 290 2039 291 2096 291C2153 291 2211 292 2268 294C2325 296 2383 300 2440 303V322H-1000Z" />
      </g>
      <path className={styles.camp} d="M1030 303c5-24 17-39 31-39s28 16 33 39Z" />
      <path className={styles.door} d="M1053 303c0-12 3-20 8-25 5 5 9 13 10 25Z" />
    </svg>
  );
}
