using System.Text.RegularExpressions;

namespace ModKit;

public sealed partial class Story
{
    // A phone line as the game sends it: a message, a choice (Note names the branch it opens), or a post picture (Pic).
    private sealed record Entry(string Kind, string Key, string? Who, string? Note = null, string? Step = null, string? Next = null, int Br = 0, bool Pic = false)
    {
        public string? Next { get; set; } = Next;
        public string? Step { get; set; } = Step;
    }

    private sealed class PhoneRow { public int Type, Flag; public List<string> Info = new(); public List<int> Num = new(); }

    private readonly Dictionary<string, List<Entry>> phone = new();
    private readonly List<(string Id, string Npc, string Title, List<PhoneRow> Rows)> letterOrder = new();

    private static int Int(string s) => int.TryParse(s.Trim(), out int n) ? n : 0;

    // The older letter table: Info1..Info10 columns, ';' between the lines of a column, ',' between the lines of the branches. Port of the old editor's letter_rows_old.
    private void LetterRowsOld()
    {
        foreach (var r in g.Table("phonemsg/letterinfo.txt"))
        {
            if (!int.TryParse(r["ID"], out _)) continue;
            var tmp = new List<string[]>();
            for (int k = 1; k <= 10; k++)
                foreach (string v in r["Info" + k].Split(';')) if (v != "") tmp.Add(v.Split(','));
            var types = r["InfoType"].Split(';');
            var single = new List<PhoneRow>();
            var branch = new List<PhoneRow>[] { new(), new(), new() };
            var sub = new Dictionary<int, int>();
            bool dobranch = false;
            void Flush() { foreach (var b in branch) single.AddRange(b); }
            for (int j = 0; j < types.Length; j++)
            {
                if (!int.TryParse(types[j], out int itype)) continue;
                string[]? cur = j < tmp.Count ? tmp[j] : null;
                var row = new PhoneRow { Type = itype };
                if (dobranch && (itype == 2 || (cur != null && cur.Length == 1))) { dobranch = false; Flush(); }
                bool add = true;
                if (itype == 2 && cur != null)
                {
                    branch = new List<PhoneRow>[] { new(), new(), new() }; dobranch = true; sub.Clear();
                    var keep = new List<string>();
                    for (int k = 1; k <= cur.Length; k++) if (cur[k - 1] != "0") { sub[k] = keep.Count + 1; row.Num.Add(keep.Count + 1); keep.Add(cur[k - 1]); }
                    cur = keep.ToArray();
                }
                else if (cur != null && cur.Length > 1)
                {
                    for (int k = 1; k <= cur.Length; k++)
                    {
                        var ins = k <= 3 ? branch[k - 1] : null;
                        string x = cur[k - 1];
                        if (x == "0" || x == "NULL") { if (ins is { Count: > 0 }) ins[^1].Flag = 2; continue; }
                        var b = new PhoneRow { Type = itype, Flag = j == types.Length - 1 ? 2 : 1, Info = new() { x }, Num = new() { sub.GetValueOrDefault(k, k) } };
                        if (ins is { Count: > 0 }) ins[^1].Flag = 0;
                        ins?.Add(b);
                    }
                    add = false;
                }
                else if (j == types.Length - 1) row.Flag = 2;
                if (add) { row.Info = cur?.ToList() ?? new(); single.Add(row); }
            }
            if (dobranch) Flush();
            letterOrder.Add((r["ID"].Trim(), r["NpcId"].Trim(), r["InfoTitle"].Trim(), single));
        }
    }

    private static Dictionary<string, string> TriggerLabels(Game g, string file, string afterWhat)
    {
        var labels = new Dictionary<string, string>();
        foreach (var r in g.Table(file))
        {
            if (r["ID"] == "") continue;
            string t = r["LimitType1"].Split(',')[0].Trim();
            var nums = Regex.Matches(r["LimitInfo1"].Split(',')[0], @"\d+").Select(m => m.Value).ToList();
            if (t == "8" && nums.Count >= 2) labels[r["ID"]] = $"after stage {nums[0]}-{nums[1]}";
            else if (t == "3" && nums.Count > 0) labels[r["ID"]] = $"affection level {nums[0]}";
            else if (t == "2" && nums.Count > 0) labels[r["ID"]] = $"after {afterWhat} #{nums[0]}";
            else if (t == "6") labels[r["ID"]] = "with a card";
            else if (t == "1" && r["LimitInfo1"].Trim() != "") labels[r["ID"]] = "after scene " + r["LimitInfo1"].Trim();
        }
        return labels;
    }

    private List<Entry> ChatSteps(List<PhoneRow> rows, string npc)
    {
        var steps = new List<Entry>();
        foreach (var row in rows)
        {
            var info = row.Info.Where(v => v != "" && v != "0").ToList();
            if (row.Type == 2)
            {
                var nums = row.Num.Count > 0 ? row.Num : info.Select((_, i) => i + 1).ToList();
                foreach (var (v, n) in info.Zip(nums)) steps.Add(new("choice", "topicinfo." + v, null, Note: $"goes to part br{n}"));
                continue;
            }
            int br = row.Num.FirstOrDefault(0);
            foreach (string v in info)
            {
                if (v == "NULL")
                {
                    var last = steps.LastOrDefault(s => s.Br == br);
                    if (last != null) last.Next = "end";
                    continue;
                }
                string key = "topicinfo." + v;
                bool pic = g.Text(key)?.Contains("image") == true;
                string? step = br > 0 && steps.All(s => s.Step != $"br{br}") ? $"br{br}" : null;
                steps.Add(new("line", key, row.Type != 0 ? "playername" : npc, Step: step, Br: br, Pic: pic));
            }
            if (row.Flag != 0 && steps.Count > 0 && steps[^1].Kind == "line") steps[^1].Next = row.Flag == 1 ? "main" : "end";
        }
        if (steps.Count > 0 && steps[0].Step == null) steps[0] = steps[0] with { Step = "main" };
        return steps;
    }

    private List<Entry> MomentSteps(Row r, string npc)
    {
        var steps = new List<Entry>();
        string title = r["Title"].Trim(), post = r["TopicInfo"].Trim();
        if (title != "" && title != post) steps.Add(new("title", "topicinfo." + title, null));
        string postKey = "topicinfo." + (post == "" ? title : post);
        steps.Add(new("line", postKey, npc, Note: r["InfoImage"].Trim() == "" ? null : "pic:" + r["InfoImage"].Trim(), Pic: g.Text(postKey)?.Contains("image") == true));
        string? choiceTarget = null;
        for (int i = 1; i <= 30; i++)
        {
            string a = r[$"ReplyId{i}"].Trim(), b = r[$"ReplyInfo{i}"].Trim();
            if (a == "" && b == "") continue;
            var ids = Regex.Matches(a, @"-?\d+").Select(m => int.Parse(m.Value)).ToList();
            if (ids.Count == 0) ids.Add(0);
            var vals = b.Split(',').Select(x => x.Trim()).ToList();
            string who = ids[0] == 0 ? "playername" : ids[0].ToString();
            string? toNote = ids.Count > 1 ? "reply to " + Speaker(ids[1].ToString()) : null;
            if (ids[0] == 0 && vals.Count > 1)
            {
                foreach (string v in vals) if (v != "" && v != "0") steps.Add(new("choice", "topicinfo." + v, null, Note: $"goes to part after{i}"));
                choiceTarget = $"after{i}";
            }
            else
            {
                string key = "topicinfo." + vals[0];
                steps.Add(new("line", key, who, Note: toNote, Step: choiceTarget, Pic: g.Text(key)?.Contains("image") == true));
                choiceTarget = null;
            }
        }
        if (steps.Count > 0 && steps[0].Step == null) steps[0] = steps[0] with { Step = "main" };
        return steps;
    }

    private IEnumerable<Group> Phone()
    {
        var contacts = new Dictionary<(string Kind, string Npc), List<Item>>();
        void AddScene(string kind, string id, string npc, string name, List<Entry> steps)
        {
            if (steps.All(s => s.Kind != "line" && s.Kind != "choice")) return;
            phone[id] = steps;
            if (!contacts.TryGetValue((kind, npc), out var scenes)) contacts[(kind, npc)] = scenes = new();
            scenes.Add(new(id, name));
        }

        var whenLetter = TriggerLabels(g, "phonemsg/letterevent.txt", "chat");
        var whenBbs = TriggerLabels(g, "phonemsg/bbsevent.txt", "moment");

        letterOrder.Clear();
        LetterRowsOld();
        var byId = letterOrder.GroupBy(x => x.Id).ToDictionary(x => x.Key, x => x.SelectMany(y => y.Rows).ToList());
        var npcOf = letterOrder.GroupBy(x => x.Id).ToDictionary(x => x.Key, x => x.First().Npc);
        var titleOf = letterOrder.GroupBy(x => x.Id).ToDictionary(x => x.Key, x => x.First().Title);
        foreach (var r in g.Table("phonemsg/letterinfonew.txt"))
        {
            if (r["ID"] == "") continue;
            string id = r["ID"].Trim();
            if (!npcOf.ContainsKey(id)) npcOf[id] = r["NpcId"].Trim() == "" ? "0" : r["NpcId"].Trim();
            if (!titleOf.ContainsKey(id)) titleOf[id] = r["InfoTitle"].Trim();
            if (!byId.TryGetValue(id, out var list)) byId[id] = list = new();
            list.Add(new PhoneRow
            {
                Type = Int(r["InfoType"]), Flag = Int(r["InfoFlag"]),
                Info = r["Info"].Split(',').Select(x => x.Trim()).Where(x => x != "").ToList(),
                Num = r["InfoNum"].Split(',').Where(x => x.Trim() != "").Select(Int).ToList()
            });
        }
        foreach (var (lid, rows) in byId)
        {
            string npc = npcOf.GetValueOrDefault(lid, "0");
            string title = titleOf.GetValueOrDefault(lid, "");
            string name = (title == "" ? "Chat " + lid : g.Text("topicinfo." + title) ?? "Chat " + lid) + (whenLetter.TryGetValue(lid, out var when) ? " (" + when + ")" : "");
            AddScene("Private chats", $"p:Private chats/{lid}", npc, name, ChatSteps(rows, npc));
        }

        foreach (var r in g.Table("phonemsg/bbsinfo.txt"))
        {
            if (r["ID"] == "") continue;
            string npc = r["NpcId"].Trim();
            string name = (g.Text("topicinfo." + r["Title"]) ?? r["ID"]) + (whenBbs.TryGetValue(r["ID"], out var when) ? " (" + when + ")" : "");
            AddScene("Moments", $"p:Moments/{r["ID"]}", npc, name, MomentSteps(r, npc));
        }

        foreach (var ((kind, npc), list) in contacts)
            yield return new("NEXT HORIZON", kind, npc == "0" ? "Manager" : Speaker(npc) ?? npc, list);
    }
}
