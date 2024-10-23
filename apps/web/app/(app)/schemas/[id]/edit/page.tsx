"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useParams, useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { SchemaForm } from "@/components/schema-form";
import { ErrorState, LoadingBlock, PageHeader } from "@/components/ui";
import { schemasApi, type Schema } from "@/lib/api";
export default function EditSchema(){const{id}=useParams<{id:string}>();const router=useRouter();const q=useQuery({queryKey:["schema",id],queryFn:async()=>(await schemasApi.get(id)).data});const mutation=useMutation({mutationFn:(payload:Partial<Schema>)=>schemasApi.update(id,payload),onSuccess:()=>{toast.success("Changes saved");router.push(`/schemas/${id}`)},onError:()=>toast.error("Could not save changes")});return <div className="page"><PageHeader eyebrow="Schema builder" title="Edit extraction schema" description="Changes affect future extractions; existing results are preserved."/>{q.isLoading?<LoadingBlock/>:q.isError||!q.data?<ErrorState/>:<SchemaForm initial={q.data} pending={mutation.isPending} label="Save changes" onSubmit={payload=>mutation.mutate(payload)}/>}</div>}
