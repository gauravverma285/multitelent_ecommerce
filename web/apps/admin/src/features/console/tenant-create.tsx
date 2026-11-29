"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ApiError } from "@platform/api-client/http";
import { usePlansList, useTenantsCreate } from "@platform/api-client/platform";
import {
  Alert,
  Button,
  Card,
  CardContent,
  Field,
  FormField,
  PageHeader,
  Select,
} from "@platform/ui";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { z } from "zod";

const schema = z.object({
  name: z.string().min(1, "Enter the store name.").max(200),
  slug: z
    .string()
    .regex(/^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/, "3–63 lowercase letters, digits or hyphens."),
  owner_email: z.email("Enter the owner's email."),
  owner_first_name: z.string().max(100).optional(),
  owner_last_name: z.string().max(100).optional(),
  plan_code: z.string().optional(),
  activate: z.boolean(),
});
type Values = z.infer<typeof schema>;

export function TenantCreate() {
  const router = useRouter();
  const plans = usePlansList();
  const create = useTenantsCreate();
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { activate: true } });
  const errors = form.formState.errors;

  const onSubmit = form.handleSubmit(async (v) => {
    try {
      const res = await create.mutateAsync({ data: { ...v, plan_code: v.plan_code || "" } });
      router.push(`/tenants/${res.data.id}`);
    } catch (err) {
      if (err instanceof ApiError) {
        for (const [field, msgs] of Object.entries(err.fields)) {
          form.setError(field as keyof Values, { message: msgs.join(" ") });
        }
      }
    }
  });

  return (
    <div className="max-w-2xl">
      <PageHeader
        title="New store"
        description="The owner receives an email invitation to choose their own password."
      />
      <Card>
        <CardContent className="pt-6">
          <form className="grid gap-4" onSubmit={onSubmit} noValidate>
            {create.error && !Object.keys(create.error.fields).length ? (
              <Alert variant="destructive">{create.error.message}</Alert>
            ) : null}
            <FormField label="Store name" error={errors.name?.message} {...form.register("name")} />
            <FormField
              label="Subdomain"
              hint="The store will be available at <subdomain>.<platform domain>."
              error={errors.slug?.message}
              {...form.register("slug")}
            />
            <div className="grid gap-4 md:grid-cols-2">
              <FormField label="Owner first name" {...form.register("owner_first_name")} />
              <FormField label="Owner last name" {...form.register("owner_last_name")} />
            </div>
            <FormField
              label="Owner email"
              type="email"
              error={errors.owner_email?.message}
              {...form.register("owner_email")}
            />
            <Field label="Plan" htmlFor="plan_code" error={errors.plan_code?.message}>
              <Select id="plan_code" {...form.register("plan_code")}>
                <option value="">No plan yet</option>
                {(plans.data?.data ?? [])
                  .filter((p) => p.is_active)
                  .map((p) => (
                    <option key={p.id} value={p.code}>
                      {p.name}
                      {p.trial_days ? ` (${p.trial_days}-day trial)` : ""}
                    </option>
                  ))}
              </Select>
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" {...form.register("activate")} /> Activate immediately
            </label>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? "Creating…" : "Create store"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
