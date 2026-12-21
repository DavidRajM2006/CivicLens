# Running a small pilot

**No pilot has been run yet.** This guide is for collecting real reports, with consent, to find out whether CivicLens matches them well. Until then, every published figure comes from synthetic or presumed data.

## 1. Prepare

- Name one person who is responsible for the data, and pick a date to delete it.
- Check whether your college, employer or local rules require approval first. The consent wording below is a starting point, not legal advice.
- Take adults only, in one small neighbourhood. Several people reporting the same problem is what makes the pilot useful.
- Aim for at least 100 reports and 50 true duplicate pairs. Smaller samples give very uncertain scores.
- Host it over HTTPS with `COOKIE_SECURE=true` if people will use their own devices. As supplied, the app is reachable only from the computer it runs on.
- Remove the DEMO data and create a real admin (see the README). Reports made from DEMO accounts are always marked DEMO.

## 2. Ask for consent

> We are testing CivicLens, a student or research tool that groups similar reports of local problems. **It is not a government service, and nothing you submit is sent to a municipality.** For urgent danger, contact the emergency services.
>
> We store your account name and email, and the text, category, time, location and photos you submit. Project members will read your reports to judge which describe the same problem. Please leave out names, phone numbers, faces and number plates.
>
> Taking part is voluntary. You can stop at any time and ask us to delete your data by contacting [NAME AND CONTACT]. We will delete all pilot data by [DATE]. We will publish only totals and scores, not your reports.
>
> ☐ I am 18 or older, I have read this, and I agree to take part.

Keep the signed or ticked consent separately from the reports. The app does not collect consent itself.

## 3. Label pairs

Run these from `backend/`. To rehearse with DEMO reports first, add `--demo` to `export`.

```
.venv\Scripts\python -m scripts.pilot export ..\data\pilot\pairs.csv
```

Give a copy to two people. Each fills in `is_duplicate` alone, without looking at the app's scores:

- **1**: both reports describe the same problem at the same place, and one repair would fix both.
- **0**: anything else, including two potholes on one road, or a problem that returned after a repair.

Then combine the copies. Disagreements are left blank for the two people to settle together.

```
.venv\Scripts\python -m scripts.pilot combine ..\data\pilot\a.csv ..\data\pilot\b.csv ..\data\pilot\agreed.csv
```

## 4. Evaluate

```
.venv\Scripts\python -m scripts.evaluate_matching --pairs ..\data\pilot\agreed.csv
```

Add `--provider tfidf --provider fastembed` to compare the embedding model too. Report the "tuned on dev" rows, the number of test pairs and the labellers' kappa. If text matching does not beat "rules", say so, and consider lowering the text weight.

The exported pairs lie within twice the app's distance and time limits, so recall does not cover duplicates further apart than that. Categories added after installation are treated as having no matching group during evaluation.

## 5. Finish

Files in `data/pilot/` contain people's words and locations. They are excluded from git; do not email or publish them. On the agreed date, delete that folder. `docker compose down -v` **permanently deletes** the whole database and all photos.
