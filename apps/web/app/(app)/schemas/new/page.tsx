"use client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { SchemaForm } from "@/components/schema-form";
import { PageHeader } from "@/components/ui";
import { schemasApi, type Schema } from "@/lib/api";
export default function NewSchema(){const router=useRouter();const mutation=useMutation({mutationFn:(payload:Partial<Schema>)=>schemasApi.create(payload),onSuccess:r=>{toast.success("Schema created");router.push(`/schemas/${r.data.id}`)},onError:()=>toast.error("Could not create schema")});return <div className="page"><PageHeader eyebrow="Schema builder" title="New extraction schema" description="Describe the fields to extract. Clear labels and hints improve extraction quality."/><SchemaForm pending={mutation.isPending} onSubmit={payload=>mutation.mutate(payload)}/></div>}
