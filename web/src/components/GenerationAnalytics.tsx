import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

interface Row {
 id: string; provider: string; model: string; status: string; delivered: boolean;
 tokens: Record<string, number | null>; provider_invocations: number | null; modeling_passes: number | null;
 duration_seconds: number | null; phase_seconds: Record<string, number>; quality: Record<string, number | null>;
 termination_reason: string | null; actual_provider_charge_usd: number | null; actual_charge_source: string;
 equivalent_api_cost_usd: number | null; stage_inference_cost_usd: Record<string, number | null>;
 infrastructure_estimates_usd: Record<string, number>; total_estimated_operating_usd: number | null;
 known_cost_subtotal_usd: number; estimated_profit_usd: number | null; revenue_estimate_usd: number | null;
 pricing_source: string; pricing: {version?: string; source?: string} | null; incomplete_cost: boolean;
}
interface Group { provider: string; model: string; generations: number; delivered: number; success_rate: number;
 average_latency_seconds: number | null; average_passes: number | null; average_visual_quality: number | null;
 average_known_cost_usd: number; cost_per_delivered_asset_usd: number | null; incomplete_cost_sessions: number; }
const fields: Record<string,string> = {concept_image_usd:"Unknown concept cost override ($/board)",credit_price_usd:"Revenue per credit ($)",subscription_allocation_usd:"Subscription revenue per generation ($)",render_hour_usd:"Rendering per hour ($)",compute_hour_usd:"Other compute per hour ($)",storage_gb_month_usd:"Storage per GB/month ($)",retained_months:"Months retained",infrastructure_per_generation_usd:"Other infrastructure per generation ($)"};
const money = (value: number | null | undefined) => value == null ? "Unavailable" : `$${value.toFixed(5)}`;
const value = (v: number | null | undefined) => v == null ? "Unavailable" : v.toLocaleString(undefined,{maximumFractionDigits:2});

export function GenerationAnalytics({sessionId}: {sessionId: string}) {
 const [policy,setPolicy]=useState<Record<string,number>>({retained_months:1});
 const [data,setData]=useState<{sessions:Row[];groups:Group[];provider_groups?:Group[];skipped_corrupt_sessions:number}|null>(null);
 const [error,setError]=useState("");
 const load = () => {setError("");fetch(`/api/analytics?${new URLSearchParams(Object.entries(policy).map(([k,v])=>[k,String(v)]))}`).then(async response=>{const body=await response.json();if(!response.ok)throw new Error(body.error);setData(body);}).catch(e=>setError(String(e)));};
 useEffect(()=>{load();},[sessionId]);
 const row=data?.sessions.find(item=>item.id===sessionId);
 return <Card><CardHeader><CardTitle>Generation analytics & profitability</CardTitle></CardHeader><CardContent className="space-y-5">
 <p className="text-sm text-muted-foreground">Offline estimates from saved telemetry. Equivalent API cost is not a bill. Missing historical usage is unavailable; failed attempts remain in aggregate costs. Visual scores are model evaluations, not human approval.</p>
 <div className="grid gap-3 sm:grid-cols-3">{Object.entries(fields).map(([key,label])=><label key={key} className="space-y-1 text-sm">{label}<Input type="number" min="0" step="0.001" value={policy[key]??(key === "concept_image_usd" ? "" : 0)} onChange={e=>setPolicy({...policy,[key]:Number(e.target.value)})}/></label>)}</div>
 <Button variant="outline" onClick={load}>Recalculate</Button>{error&&<p role="alert">{error}</p>}
 {row&&<><p>{row.provider} · {row.model} · {row.status} · {row.delivered?"Export delivered":"No export delivery"}</p>
 <div className="grid gap-2 sm:grid-cols-3">{Object.entries(row.tokens).map(([key,n])=><div key={key} className="rounded-md border p-3 text-sm">{key.replace(/_/g," ")}: {value(n)}</div>)}</div>
 <p className="text-sm">Calls: {value(row.provider_invocations)} · Passes: {value(row.modeling_passes)} · Duration: {value(row.duration_seconds)}s</p>
 <p className="text-sm">Quality — first: {value(row.quality.first)} · final: {value(row.quality.final)} · best: {value(row.quality.best)}</p>
 <p className="text-sm break-words">Termination: {row.termination_reason??"Unavailable"}</p>
 <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th>Phase</th><th>Seconds</th></tr></thead><tbody>{Object.entries(row.phase_seconds).map(([phase,seconds])=><tr key={phase}><td>{phase}</td><td>{value(seconds)}</td></tr>)}</tbody></table></div>
 <div className="overflow-x-auto"><table className="w-full text-left text-sm"><tbody>
 <tr><td>Actual provider charge ({row.actual_charge_source})</td><td>{money(row.actual_provider_charge_usd)}</td></tr>
 <tr><td>Equivalent paid API estimate</td><td>{money(row.equivalent_api_cost_usd)}</td></tr>
 {Object.entries(row.stage_inference_cost_usd).map(([stage,cost])=><tr key={stage}><td>{stage} inference estimate</td><td>{money(cost)}</td></tr>)}
 {Object.entries(row.infrastructure_estimates_usd).map(([stage,cost])=><tr key={stage}><td>{stage} estimate (configured rates)</td><td>{money(cost)}</td></tr>)}
 <tr><td>Total operating estimate</td><td>{money(row.total_estimated_operating_usd)}</td></tr><tr><td>Known subtotal (may exclude unknown usage)</td><td>{money(row.known_cost_subtotal_usd)}</td></tr><tr><td>Allocated revenue</td><td>{money(row.revenue_estimate_usd)}</td></tr><tr><td>Estimated profit</td><td>{money(row.estimated_profit_usd)}</td></tr>
 </tbody></table></div><p className="text-xs text-muted-foreground">Pricing: {row.pricing?.version??"Unavailable"} · {row.pricing_source}. {row.incomplete_cost?"Incomplete costs: profit cannot be established.":"Infrastructure uses your configured rates."} {row.pricing?.source&&<a href={row.pricing.source} target="_blank" rel="noreferrer">Official pricing source</a>}</p></>}
 <h3 className="font-medium">All attempts by provider and model</h3><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr>{["Provider/model","Attempts","Delivered","Success","Avg seconds","Avg passes","Avg quality","Avg known cost","Cost/delivery","Missing cost"].map(h=><th key={h} className="pr-4">{h}</th>)}</tr></thead><tbody>{[...(data?.provider_groups??[]),...(data?.groups??[])].map(g=><tr key={g.provider+g.model}><td>{g.provider}/{g.model}</td><td>{g.generations}</td><td>{g.delivered}</td><td>{(g.success_rate*100).toFixed(1)}%</td><td>{value(g.average_latency_seconds)}</td><td>{value(g.average_passes)}</td><td>{value(g.average_visual_quality)}</td><td>{money(g.average_known_cost_usd)}</td><td>{money(g.cost_per_delivered_asset_usd)}</td><td>{g.incomplete_cost_sessions}</td></tr>)}</tbody></table></div>
 <p className="text-xs text-muted-foreground">Skipped unreadable sessions: {data?.skipped_corrupt_sessions??0}. Success means an exported asset exists; it does not establish artistic acceptance.</p>
 </CardContent></Card>;
}
