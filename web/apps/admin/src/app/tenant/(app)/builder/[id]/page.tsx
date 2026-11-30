import { BuilderEditorPage } from "@/features/builder/editor";

export const metadata = { title: "Edit page" };

/** Full-bleed editor: cancels the shell padding. */
export default function Page() {
  return (
    <div className="-m-6">
      <BuilderEditorPage />
    </div>
  );
}
