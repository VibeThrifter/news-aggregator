import { googleFollowUrl } from "@/components/FollowOnGoogle";
import { sharePageUrl, shareTargets } from "@/lib/share";

describe("share", () => {
  it("shares the page without the reader's screen state", () => {
    expect(sharePageUrl("https://voorbeeld.nl/", "/event/kabinet-valt")).toBe("https://voorbeeld.nl/event/kabinet-valt");
  });

  it("gives every app the link, encoded", () => {
    const url = "https://voorbeeld.nl/event/kabinet-valt";
    const targets = shareTargets(url, "Kabinet valt: wat nu & hoe?");
    expect(targets.map((target) => target.id)).toEqual(["whatsapp", "facebook", "x", "linkedin", "telegram", "email"]);
    for (const target of targets) {
      expect(target.href).toContain(encodeURIComponent(url));
      expect(target.href).not.toContain("wat nu & hoe");
    }
    const whatsapp = new URL(targets[0].href);
    expect(whatsapp.searchParams.get("text")).toBe(`Kabinet valt: wat nu & hoe? ${url}`);
    const x = new URL(targets[2].href);
    expect(x.searchParams.get("text")).toBe("Kabinet valt: wat nu & hoe?");
    expect(x.searchParams.get("url")).toBe(url);
  });
});

describe("Volg ons op Google", () => {
  it("offers the site's own domain as a preferred source", () => {
    expect(googleFollowUrl("www.voorbeeld.nl", undefined)).toBe("https://www.google.com/preferences/source?q=voorbeeld.nl");
  });

  it("shows nothing on a test address", () => {
    for (const host of ["localhost", "127.0.0.1", "192.168.1.20", "news-abc.vercel.app"]) {
      expect(googleFollowUrl(host, undefined)).toBeNull();
    }
  });

  it("takes the owner's own link first", () => {
    expect(googleFollowUrl("localhost", "https://news.google.com/publications/x")).toBe("https://news.google.com/publications/x");
  });
});
