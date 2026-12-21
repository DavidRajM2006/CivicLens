import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";
import { api, type NewReport } from "../api/client";
import { ErrorNote, Loading, Success } from "../components/ui";

const LocationPicker = lazy(() => import("../components/ReportMap").then((m) => ({ default: m.LocationPicker })));
const MAX_BYTES = 5 * 1024 * 1024;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

const localNow = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
};

export default function SubmitPage() {
  const client = useQueryClient();
  const categories = useQuery({ queryKey: ["categories"], queryFn: () => api.categories() });
  const [point, setPoint] = useState<[number, number] | null>(null);
  const [showMap, setShowMap] = useState(false);
  const [problem, setProblem] = useState<Error | null>(null);
  const [locating, setLocating] = useState(false);

  const submit = useMutation({
    mutationFn: async ({ body, photo }: { body: NewReport; photo: File | null }) => {
      const report = await api.createReport(body);
      // The report is already saved, so a photo problem is a warning rather than a failure.
      const photoError = photo ? await api.addImage(report.id, photo).then(() => null, (e: Error) => e.message) : null;
      return { report, photoError };
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["reports"] }),
  });

  const locate = () => {
    setProblem(null);
    if (!navigator.geolocation) return setProblem(new Error("This browser cannot share a location."));
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => { setLocating(false); setPoint([coords.latitude, coords.longitude]); },
      () => { setLocating(false); setProblem(new Error("Your location was not available. Enter an area or landmark instead.")); },
      { timeout: 10_000 },
    );
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim() || undefined;
    const photo = form.get("photo") as File | null;
    const hasPhoto = photo && photo.size > 0;
    if (!point && !text("area") && !text("location_text")) {
      return setProblem(new Error("Give an approximate location: an area, a landmark or a map point."));
    }
    if (hasPhoto && !TYPES.includes(photo.type)) return setProblem(new Error("The photo must be a JPEG, PNG or WebP image."));
    if (hasPhoto && photo.size > MAX_BYTES) return setProblem(new Error("The photo must be 5 MB or smaller."));
    setProblem(null);
    const when = text("occurred_at");
    submit.mutate({
      photo: hasPhoto ? photo : null,
      body: {
        category_id: Number(form.get("category_id")),
        description: text("description") ?? "",
        area: text("area"),
        location_text: text("location_text"),
        latitude: point ? Number(point[0].toFixed(5)) : undefined,
        longitude: point ? Number(point[1].toFixed(5)) : undefined,
        occurred_at: when ? new Date(when).toISOString() : undefined,
      },
    });
  };

  if (submit.isSuccess) {
    const { report, photoError } = submit.data;
    return (
      <div className="narrow">
        <h1>Report saved</h1>
        <Success>Report #{report.id} is saved in CivicLens. It has not been sent to any government body.</Success>
        {photoError && <ErrorNote error={new Error(`The photo was not added: ${photoError}`)} />}
        <p className="actions">
          <Link className="button primary" to={`/reports/${report.id}`}>View report</Link>
          <button type="button" onClick={() => { submit.reset(); setPoint(null); setShowMap(false); }}>Make another</button>
        </p>
      </div>
    );
  }
  if (categories.isLoading) return <Loading />;
  if (categories.error) return <ErrorNote error={categories.error} retry={() => categories.refetch()} />;

  return (
    <div className="narrow">
      <h1>Report a problem</h1>
      <p className="lead">Please leave out names, phone numbers and other personal details.</p>
      <form className="card form" onSubmit={onSubmit}>
        <label>
          What kind of problem is it?
          <select name="category_id" required defaultValue="">
            <option value="" disabled>Choose a category</option>
            {categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <label>
          What did you see?
          <textarea name="description" required minLength={10} maxLength={2000} rows={4} />
          <small>At least 10 characters. Say what is wrong and what is nearby.</small>
        </label>
        <fieldset>
          <legend>Where is it?</legend>
          <label>Area or neighbourhood<input name="area" maxLength={100} /></label>
          <label>Street or landmark<input name="location_text" maxLength={200} /></label>
          <div className="actions">
            <button type="button" onClick={locate} disabled={locating}>{locating ? "Finding you…" : "Use my location"}</button>
            <button type="button" onClick={() => setShowMap(!showMap)} aria-expanded={showMap}>
              {showMap ? "Hide map" : "Pick on a map"}
            </button>
            {point && <button type="button" onClick={() => setPoint(null)}>Remove map point</button>}
          </div>
          {!showMap && <small>The map loads images from OpenStreetMap, which will see the area you view.</small>}
          {point && <p className="meta" role="status">Map point: {point[0].toFixed(5)}, {point[1].toFixed(5)}</p>}
          {showMap && (
            <Suspense fallback={<Loading what="Loading map" />}>
              <LocationPicker value={point} onPick={setPoint} />
            </Suspense>
          )}
        </fieldset>
        <label>
          When did you see it?
          <input name="occurred_at" type="datetime-local" max={localNow()} />
          <small>Leave blank for now.</small>
        </label>
        <label>
          Photo (optional)
          <input name="photo" type="file" accept={TYPES.join(",")} />
          <small>JPEG, PNG or WebP, up to 5 MB. Location data inside the photo is removed.</small>
        </label>
        <ErrorNote error={problem ?? submit.error} />
        <button className="primary" disabled={submit.isPending}>{submit.isPending ? "Saving…" : "Save report"}</button>
      </form>
    </div>
  );
}
