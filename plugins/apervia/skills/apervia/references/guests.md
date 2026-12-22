# Guests

A guest is a person from outside the workspace who uses one or more
environments of an app, for example a client or a contractor. A guest is
never a member, a builder or an approver. To give a person of the workspace
access, use [sharing.md](sharing.md).

| The person wants | Command | Needs approval |
| --- | --- | --- |
| To invite a guest to the app | `apervia guests invite <email> --env <env> --method <method>` | Yes, an administrator |
| To give a guest of the app one more environment | `apervia guests add-env <email> <env>` | Yes, an administrator |
| To see the guests, and the requests that wait | `apervia guests list` | No |
| To take an environment from a guest | `apervia guests remove-env <email> <env>` | No, at once |
| To remove a guest from the app | `apervia guests remove <email>` | No, at once |
| To change what a guest can do in the app | `apervia guests permissions grant <email> <permission>`, or `revoke` | No, at once |

Put `APERVIA_CLIENT=claude-skill` in front of each command, and add `--json`
when you read the output. The commands use the app of the link of the folder.
For another app, add `--app <app>`.

If the CLI does not know the command `guests`, ask the person to run
`! apervia cli update`, and try again. If the CLI still does not know it, or
the platform says that it has no guests, tell the person that guests are not
available to them yet, and stop. Do not make the app public and do not add a
sign-in page to the app instead.

## Invite a guest

1. **Read the list.** Run `apervia guests list --json`. If the guest has the
   environment, or a request for it waits (`pending`), say so and stop. If the
   guest has another environment of the app, use `add-env`: the guest keeps
   the sign-in method, so there is no method to ask about.
2. **Know the email and the environment.** Use the exact email that the person
   gives. Never guess one. `apervia app show <app> --json` lists the
   environments. If there is more than one, ask which one. A guest can also
   use an environment that is not live.
3. **Find the method to propose.** See the next section.
4. **Ask the person.** In one question, say who gets access, to which
   environment, and how the guest will sign in. Show the method that you
   propose, why, and the other two. Wait for the answer.
5. **Invite**, with the method that the person chose:

   ```sh
   APERVIA_CLIENT=claude-skill apervia guests invite jo@partner.example --env production --method google --json
   ```

   Always give `--method`. Without it, the platform chooses a method and makes
   the request before the person sees the choice. For more environments, give
   `--env` again. Each environment is one request.
6. **Say that it waits.** See [Approval](#approval).

Add `--permission <name>` only when the person asks for it. The permission
must exist in the app (see [sharing.md](sharing.md)).

## The sign-in method

A guest has no password. The method is one of these:

| Method | The guest signs in with | Propose it when each mail server of the domain ends with |
| --- | --- | --- |
| `google` | A Google account with this email | `aspmx.l.google.com`, `smtp.google.com` or `.googlemail.com` |
| `microsoft` | A Microsoft work or school account with this email | `.mail.protection.outlook.com` or `.mx.microsoft` |
| `email` | A link in an email | Anything else, or when the lookup fails |

Look up the mail servers of the domain, the part of the email after the `@`.
Give only the domain, never the whole email:

```sh
node -e 'require("dns").resolveMx(process.argv[1], (e, r) => console.log(e ? e.code : r.map(x => x.exchange).join("\n")))' partner.example
```

With no Node.js, use `dig +short MX partner.example` or
`nslookup -type=mx partner.example`. Do not install a program for this.

For a personal Gmail address the proposal is `email`, but `google` also works.

The lookup gives a proposal, not a decision. **Never choose the method for the
person**, also when the proposal looks certain, and also when the person
asked only to "invite Jo". If the person does not know, they can ask the guest
which account they use. An administrator can still change the method.

## Approval

Each invitation, and each new app or environment of a guest, is a **request**.
Only an administrator of the workspace approves it, and only in the console.
This is also true when the person is an administrator.

1. After `invite` or `add-env`, read each item of `requests`. Give the person
   its `link`, and say that the guest has no access until an administrator
   approves it there. The guest gets an email after the approval.
2. When `created` is `false`, the same request waited already, and nothing
   changed. The request keeps its own method and permissions. If they are not
   what the person wants, ask, then withdraw it with
   `apervia requests withdraw <id>` and invite again. Only the person who made
   a request can withdraw it.
3. Never approve, never ask anybody to approve, and never try to give the
   access in another way.

When you give more than one environment, some can fail. Then the document has
`requests` for the ones that worked and `failed` for the others. Tell the
person both.

## The list

`apervia guests list --json` gives `guests`. Each has a `state`:

| `state` | It means |
| --- | --- |
| `pending` | An administrator has not approved the guest yet |
| `invited` | Approved, but the guest has not accepted the invitation |
| `active` | The guest accepted the invitation |

`pending` in a guest is the list of the requests that wait. `--all` shows
every guest of the workspace, and only an administrator can read it.

## Remove a guest

The change takes effect at once, and to give the access back needs a new
approval. The command does not ask, so you must: say which guest loses which
environments, and wait for a "yes". `remove` takes every environment of this
app. The guest keeps the other apps.

A removal does not withdraw a request that waits: an approval would give the
guest access again. `remove --json` shows those requests in `pending`. Tell
the person, and ask whether to withdraw each one. After `remove-env`, read
the list to find them.

## When the CLI refuses

| `code` | Do this |
| --- | --- |
| `already_member` | The person is in the workspace. Use [sharing.md](sharing.md) |
| `guest_has_access` | Nothing to do. Say so |
| `guest_method_conflict` | The guest has another method already, and only an administrator changes it. Tell the person which one, and ask before you run the command again with no `--method` |
| `guest_directory_not_found` | Microsoft has no work or school account for this domain. Ask the person to choose `google` or `email` |
| `guest_not_found` | The app has no such guest. Read the list, and check the email with the person |
