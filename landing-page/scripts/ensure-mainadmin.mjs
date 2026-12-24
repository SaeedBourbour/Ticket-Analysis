import { PrismaClient } from "@prisma/client";
import { randomBytes, scryptSync } from "crypto";

const USERNAME = "mainadmin";
const PASSWORD = "123@Abcx@M!n";

function hashPassword(password) {
  const salt = randomBytes(16);
  const hash = scryptSync(password, salt, 64, { N: 16384, r: 8, p: 1 });
  return ["scrypt", "16384", "8", "1", salt.toString("hex"), hash.toString("hex")].join("$");
}

const prisma = new PrismaClient();
const passwordHash = hashPassword(PASSWORD);

const user = await prisma.user.upsert({
  where: { username: USERNAME },
  create: {
    username: USERNAME,
    displayName: "Main Administrator",
    email: "mainadmin@ics.local",
    authSource: "local",
    passwordHash,
    isAdmin: true,
    isActive: true,
    disabledReason: null,
    failedLogins: 0,
    lockedUntil: null,
    groupsJson: "[]",
  },
  update: {
    displayName: "Main Administrator",
    authSource: "local",
    passwordHash,
    isAdmin: true,
    isActive: true,
    disabledReason: null,
    failedLogins: 0,
    lockedUntil: null,
  },
});

console.log(
  JSON.stringify(
    {
      ok: true,
      username: user.username,
      isAdmin: user.isAdmin,
      isActive: user.isActive,
      authSource: user.authSource,
    },
    null,
    2
  )
);
await prisma.$disconnect();
