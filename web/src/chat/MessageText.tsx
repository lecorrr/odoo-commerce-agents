import Link from "next/link";

import { pieces } from "@/chat/links";

export function MessageText({ text }: { text: string }) {
  return (
    <p>
      {pieces(text).map((piece, index) =>
        piece.address === null ? (
          piece.text
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: a message never changes
          <Address key={index} address={piece.address} text={piece.text} />
        ),
      )}
    </p>
  );
}

function Address({ address, text }: { address: string; text: string }) {
  const url = new URL(address);
  if (url.origin === window.location.origin) {
    return <Link href={`${url.pathname}${url.search}`}>{text}</Link>;
  }
  return (
    <a href={address} target="_blank" rel="noopener noreferrer nofollow">
      {text}
    </a>
  );
}
