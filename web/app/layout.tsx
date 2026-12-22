import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "Twiggy Genie — food, figured out",
  description: "Tell Genie what you feel like eating. Review every order before it is placed.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
