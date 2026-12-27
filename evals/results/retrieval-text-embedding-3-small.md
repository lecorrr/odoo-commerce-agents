# Search

- when: 2026-12-27
- embeddings: text-embedding-3-small

The model reads 6 sections, one more when the best by words is not among them, and 5 products.

| Search | Written by | First | Among those the model reads | MRR |
| --- | --- | --- | --- | --- |
| articles, by words | author | 50% | 9 of 10 (60% to 98%) | 0.66 |
| articles, by words | blind | 27% | 27 of 48 (42% to 69%) | 0.39 |
| articles, by words | blind, held out | 34% | 28 of 41 (53% to 80%) | 0.46 |
| products, by words | author | 75% | 7 of 8 (53% to 98%) | 0.79 |
| products, by words | blind | 53% | 23 of 32 (55% to 84%) | 0.61 |
| articles, by words and meaning | author | 50% | 9 of 10 (60% to 98%) | 0.64 |
| articles, by words and meaning | blind | 40% | 43 of 48 (78% to 95%) | 0.59 |
| articles, by words and meaning | blind, held out | 44% | 37 of 41 (77% to 96%) | 0.63 |
| products, by words and meaning | author | 75% | 7 of 8 (53% to 98%) | 0.81 |
| products, by words and meaning | blind | 59% | 29 of 32 (76% to 97%) | 0.73 |

## What the model would not see

- by words: «палатку в стіралку можна? вся в болоті після походу» → care#Намет (not found)
- by words: «до весни спальник хай лежить скручений в чохлі чи краще дістати» → care#Як зберігати (place 7)
- by words: «важу 52 кг, скільки максимум можна на себе вантажити щоб спина не відпала» → choosing-a-backpack#Вага з речами (place 7)
- by words: «йдемо вперше, обіцяють дощі. є сенс доплачувати за пуховий?» → choosing-a-sleeping-bag#Пух чи синтетика (not found)
- by words: «нас троє, їдемо машиною на озеро на тиждень. трьохмісної вистачить чи буде тісно?» → choosing-a-tent#Скільки місць (not found)
- by words: «а нашо та зимова палатка, хіба звичайна в лютому не вистоїть?» → choosing-a-tent#Сезон (not found)
- by words: «палатка три кіла на двох, сильно важко буде нести?» → choosing-a-tent#Вага (place 7)
- by words: «від якої сумми пересилка за ваш рахунок» → delivery#Скільки коштує (not found)
- by words: «если сейчас закажу, сегодня отправите или уже завтра?» → delivery#Коли відправляємо (not found)
- by words: «Добрий день! Ми зараз з дітьми у Польщі. Чи можете надіслати спальники сюди? За пересилку доплачу» → delivery#Чи відправляємо за кордон (not found)
- by words: «без предоплати відправляєте?» → payment#, payment#При отриманні (not found)
- by words: «розсрочка від моно є?» → payment#Розстрочка, валюта й закордонні картки (not found)
- by words: «купила чоловіку рюкзак а йому колір не зайшов. бірки на місці, не ношений. поміняєте?» → returns#Товар не підійшов (not found)
- by words: «я вам спальник еще в понедельник обратно отправил, когда деньги вернете??» → returns#Коли повернуться гроші (not found)
- by words: «хочу здати карімат назад, куди слати і шо для цього треба» → returns#Як оформити (not found)
- by words: «ви в києві де знаходитесь? хочу приїхати поміряти рюкзак» → shop# (not found)
- by words: «на розетці ви є? маю там бонуси» → shop#Де нас знайти (not found)
- by words: «а можна палтку не купляти, а взяти в оренду на вихідні?» → shop#Чи даємо речі напрокат (place 8)
- by words: «на лямці рюкзака нитки полізли після першого ж походу. це гарантійний випадок?» → warranty#Що покриває (not found)
- by words: «искра от костра прожгла палатку, по гарантии поменяете?» → warranty#Чого не покриває (not found)
- by words: «фонарик перестав заряжатись. якщо відправлю вам, скільки чекати поки зробите?» → warranty#Що робити (not found)
- by words: «Чи можна забрати замовлення самому?» → delivery#Кур'єр і самовивіз (not found)
- by words: «заказ подтвердили еще утром а ттн так и нет. сегодня отправите или как» → delivery#Коли відправляємо (not found)
- by words: «я з києва, можна просто підїхати на склад і забрати» → delivery#Кур'єр і самовивіз (not found)
- by words: «подарила чоловіку рюкзак а йому малий. скільик в мене днів щоб поміняти» → returns#Товар не підійшов (place 9)
- by words: «замовляла зелений а прислали помаранчевий! і шо я ще й назад за свої гроші маю відправляти??» → returns#Хто платить за пересилання (place 13)
- by words: «я вам намет ще минулого тижня назад відправив. гроші де???» → returns#Коли повернуться гроші (place 8)
- by words: «передумала щодо ліхтарика, хочу повернути. з чого почати і куди слати» → returns#Як оформити (not found)
- by words: «павербанк брав у травні, гарантйія ще діє?» → warranty#Строк гарантії (not found)
- by words: «ваша палатка протекла в першу ж зливу!! це гарантійний випадок чи сам винен?» → warranty#Що покриває (not found)
- by words: «вы на розетке есть? хочу бонусы потратить» → shop#Де нас знайти (not found)
- by words: «до літа нікуди не йдемо, спалник може лежати складений в чохлі чи йому від цього гірше» → care#Як зберігати (not found)
- by words: «на різдво йдемо на говерлу, обіцяють -12. горєлка взагалі запалиться?» → gas#У мороз (not found)
- by words: «їдемо вдвох на озеро на тиждень, палатку поставимо раз і все. двухмісної хватить?» → choosing-a-tent#Скільки місць (not found)
- by words: «сколько должна весить палатка на двоих если все тащить на себе» → choosing-a-tent#Вага (not found)
- by words: «двухместная палатка на лето, чтоб не тяжелая» → TENT-K2-GRN, TENT-K2-ORG (not found)
- by words: «палатка на двох дорослих і малого 5 років» → TENT-K3-GRN (place 12)
- by words: «палатка яку на хребті взимку не здує» → TENT-G2-RED (not found)
- by words: «карімат найдешевший» → MAT-FOAM-10 (not found)
- by words: «рюкзачок під ноут і щоб на велику їздити» → PACK-25-GRN, PACK-25-ORG (not found)
- by words: «найлегша горєлка яка є» → STOVE-ISKRA (not found)
- by words: «фонарик на голову» → LAMP-HEAD (not found)
- by words: «палки чтобы колени на спуске не болели» → POLE-PLAI (not found)
- by words: «пєнка під попу на привал» → SEAT-FOAM (not found)
- by words: «палатка» → TENT-K2-GRN, TENT-K2-ORG, TENT-K3-GRN, TENT-G2-RED, TENT-S4-BLU (not found)
- by words and meaning: «до весни спальник хай лежить скручений в чохлі чи краще дістати» → care#Як зберігати (place 8)
- by words and meaning: «від якої сумми пересилка за ваш рахунок» → delivery#Скільки коштує (place 9)
- by words and meaning: «Добрий день! Ми зараз з дітьми у Польщі. Чи можете надіслати спальники сюди? За пересилку доплачу» → delivery#Чи відправляємо за кордон (place 7)
- by words and meaning: «хочу здати карімат назад, куди слати і шо для цього треба» → returns#Як оформити (place 19)
- by words and meaning: «ви в києві де знаходитесь? хочу приїхати поміряти рюкзак» → shop# (not found)
- by words and meaning: «Як прати намет?» → care#Намет (not found)
- by words and meaning: «передумала щодо ліхтарика, хочу повернути. з чого почати і куди слати» → returns#Як оформити (not found)
- by words and meaning: «посиділи біля багаття і тепер на тенті дірка від вуглинки(( по гарантії таке міняєте?» → warranty#Чого не покриває (place 9)
- by words and meaning: «палатке четвертый год, сломалась дуга. чините такое или на выброс» → warranty#Платний ремонт (place 10)
- by words and meaning: «до літа нікуди не йдемо, спалник може лежати складений в чохлі чи йому від цього гірше» → care#Як зберігати (place 8)
- by words and meaning: «палатка яку на хребті взимку не здує» → TENT-G2-RED (place 19)
- by words and meaning: «найлегша горєлка яка є» → STOVE-ISKRA (place 8)
- by words and meaning: «фонарик на голову» → LAMP-HEAD (not found)
- by words and meaning: «BAG-P5-R» → BAG-P5-R (place 6)
