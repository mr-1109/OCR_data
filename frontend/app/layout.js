export const metadata = {
  title: "Hindi Voter PDF to Excel Extractor",
  description: "Upload Hindi voter-list PDFs, classify matching pages, and export Excel.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body style={{ margin: 0, background: "#f4f1ea" }}>{children}</body>
    </html>
  );
}
